# Developing Sap

[Build on macOS](../README.md#build-on-macos) · [Prewarming](#prewarming) · [Safety limits](#safety-limits) · [Profile a checkout](#profile-a-checkout) · [Tests](#test) · [Benchmarks](benchmark.md)

## Build locally

From `sap/` with the [macOS build tools](../README.md#build-on-macos):

```sh
blood pkg fetch
blood build --release -o git-sap
export PATH="$PWD:$PATH"
git sap -h
```

The first build needs network access to fetch Blood’s `verify` package. Rebuild `git-sap` after changing the source.

## How Sap creates a worktree

Suppose you’ve edited `README.md` and left a large `assets` folder untouched. A new worktree needs the committed README and an independent copy of the assets. Git supplies the README. APFS lets both copies of the assets use the same disk blocks until someone writes to them.

1. **Read the commit.** Git resolves the start point (default `HEAD`) and builds a [private index](../src/checkout/index.blood) from that commit. Sap reads the paths, modes and blob IDs from this index and asks Git for the checkout attributes. It leaves the source index alone.
2. **Prepare the directories.** Sap [creates directories in parallel](../src/checkout/plan.blood), one level at a time. A flat directory with at least four eligible files can use one [`fclonefileat`](../src/checkout/darwin.blood) call. Sap checks names and types against the plan before and after the clone. It clones other files individually from open descriptors and never follows symlinks to find a source file.
3. **Verify the bytes.** [Blood workers](../src/checkout/checkout.blood) take the next file as they finish. Each worker reads the private clone in chunks of up to 256 KiB and [computes its Git blob ID](../src/checkout/blob.blood) with Blood’s `std.crypto.Sha1` or `std.crypto.Sha256`, depending on the repository’s object format. It compares the digest with the index and checks that the file stayed unchanged. Git writes missing files, mismatches, symlinks, `.gitattributes` and paths that need special checkout conversions.
4. **Update the index.** Workers borrow the index read-only. Once they finish, Sap records timestamps and file identity for verified plain files. For paths subject to LF normalization, workers also look for carriage returns while hashing. If they find one, Sap leaves the stat fields empty so Git can check the conversion. Otherwise Git can skip a second read. Git still refreshes and rewrites the index and checks it against the commit.
5. **Register the worktree.** Git runs `worktree add --no-checkout`. Sap [checks the registration and `HEAD`](../src/worktree.blood), takes the index lock and moves top-level entries and the index into place. Exclusive renames prevent Sap from overwriting files another process created.

## When Sap uses Git

`git sap new -b feature/auth` picks a folder beside the checkout root, even if you run it from a subdirectory. Slashes become hyphens, so `feature/auth` and `feature-auth` pick the same folder. If it already exists, Sap stops before creating the branch. To choose another folder, use `git sap new -b feature/auth ../auth`.

For sharing, choose a **new folder on the same APFS volume**. For example, `git sap new -b feature/ui ../ui origin/main` starts at your local `origin/main` without fetching. Sap looks for matching files in the worktree you ran it from. It passes `origin/main` through to Git so your usual branch tracking settings apply.

Sap rechecks explicit revisions other than `HEAD` just before registration. If a name is ambiguous or the revision has moved, Sap hands the original request to `git worktree add`. Git also handles existing empty destinations, submodules, custom filters and some Git settings. With [`--include`](#including-ignored-directories), Sap stops instead of falling back to Git.

For cone and non-cone sparse checkouts with a full index, Sap asks Git to match tracked paths against a snapshot of the worktree’s rules. It clones selected files and uses Git to mark omitted paths with `skip-worktree`. It checks the new worktree’s rules and mode again before installing files. Sparse indexes, extra per-worktree settings and Git versions without `sparse-checkout check-rules` use ordinary Git checkout. Sparse checkouts cannot use prewarming or `--include`.

After installing the files and releasing the index lock, Sap runs the executable `post-checkout` hook located by Git in the new worktree. The hook receives the null object ID, the checked-out commit and `1`. Named post-checkout hooks use ordinary Git checkout. If the hook fails, the worktree stays registered and Sap returns the failure. Inspect the checkout before retrying.

To see how many files Sap cloned or why it used Git, run `SAP_TRACE=1 git sap new --detach ../scratch`.

## Including ignored directories

```sh
git sap new -b fix/ui ../ui origin/main --include node_modules
git sap new --detach ../scratch --include web/node_modules --include api/node_modules
```

Each `--include` selects one literal directory relative to the current worktree’s root, even from a subdirectory. Choose non-overlapping directories and a destination outside them. Both the current worktree and the new checkout must ignore each directory itself. A rule like `cache/*` that only ignores its contents is insufficient.

Sap runs three Git checks in parallel: `check-ignore` in each worktree and `ls-files` in the current one. Copying begins only after all three succeed. Tracked files inside the selection, including staged additions, stop the checkout.

**Check the source first.** The first example checks out tracked files from `origin/main` and copies `node_modules` from your current worktree. That directory can contain local secrets or dependencies that don’t match the target commit. Sap runs no installer and checks no dependency versions. Use a clean install if you’re unsure. Generated files with embedded absolute paths can still refer to the original checkout.

Sap [clones the selected files](../src/checkout/include.blood) into private staging before registration. Regular files get independent APFS clones, including separate copies of hard-linked files. Relative symlinks such as `.bin/tsc` must point directly to an existing entry inside the same selected directory. Links to other workspaces, absolute links, symlink chains, nested `.git` entries, special files and unsupported metadata such as custom file attributes stop the checkout. Directory permissions are subject to your umask.

Finish installs and builds before starting Sap. It rechecks source metadata after copying, but a directory can change between checks. With prewarming, only tracked files come from the spare. Sap always reads included directories from the invoking worktree at creation time. They stay ignored: Git can delete them when removing the worktree, even if you changed them.

With `--include`, Sap rechecks the start point after copying, even for `HEAD`. If the commit changed or preparation failed, Sap reports the problem and stops before asking Git to create a branch. The [same recovery steps](#if-creation-stops) apply once registration begins.

## Prewarming

**Prewarming trades CPU time and disk space for a shorter wait at `git sap new`.** It’s off by default. Ordinary use creates no pool, installs no hook and starts no refill worker.

```sh
git sap warm main          # prepare one private checkout of local main
git sap new -b fix/search  # use the spare if HEAD matches main
git sap cool               # remove the hook and unused spare
```

`warm` accepts any existing local branch and waits for initial preparation. It requires Git with named hook support (`git hook list`, introduced in [Git 2.54](https://github.com/git/git/blob/v2.54.0/Documentation/RelNotes/2.54.0.adoc)).

### When it saves time

The benefit depends on what happens between checkouts. If you pull changes, review a diff and then start an agent, Sap can prepare the new commit while you read. If you run `git sap new` immediately after the pull, the spare may still be rebuilding. If three agents start at once, only one can claim the waiting spare. The others create their worktrees normally.

In one local run on an M1 Pro with [Pulumi’s docs](https://github.com/pulumi/docs/tree/430261138aa08539cd598b9269bfe8f82fd49b78), an ordinary checkout took **1.52 s**. `warm` spent **1.49 s** preparing the spare. The next checkout took **0.24 s**. After a local commit, the background refresh took **3.85 s** and the next checkout took **0.28 s**.

These are individual observations. Checkout times include the first `git status --porcelain --untracked-files=no` and exclude time spent preparing a spare. The [Git, Twig and Sap comparison](benchmark.md) uses full checkouts without prewarming.

### What runs in the background

Sap checks for named hook support with `git hook list` (tested with Git 2.98.0). It registers [one named `reference-transaction` hook](../src/prewarm/warm.blood) as `hook.sap-prewarm` in local Git configuration. It leaves files in `.git/hooks` alone and refuses a name collision. The hook records the executable’s absolute path. Git invokes a short shell check on reference updates, including unrelated ones. Only a **committed** update to the selected `refs/heads/…` launches Sap. A fetch that only advances `origin/main` leaves the spare alone. The hook exits successfully even if the executable is missing or fails.

After an update or a successful matching checkout, a [short-lived worker](../src/prewarm/pool.blood) checks the latest local branch tip and prepares any missing replacement. It uses up to two Blood threads and exits when it finishes. If `main` changes again before you use the spare, the work spent preparing it goes to waste. Refills take a repository lock and recheck the branch before publishing. `new` never waits for the lock.

### Storage and safety

The private spare lives in `sap-pool-v1` under Git’s common directory, shared by linked worktrees. It has its own files and index and stays out of `git worktree list`. APFS shares unchanged file data; directory metadata, the index and files written by Git still cost space. A valid spare has no time limit. `new` can use it only when the requested commit, selected branch tip and spare all agree.

`new` claims a matching spare by exclusive rename into its private stage. Sap [checks the index and checkout attributes](../src/prewarm/spare.blood) against fingerprints saved at preparation, checks the current umask and asks Git to compare the index with the requested commit. It checks every file and ancestor for changes using APFS identity, type, permissions, size, nanosecond modification and change times, and link counts. This catches extra entries even in ignored directories. The checks rely on private storage in a trusted local repository; they don’t rehash each file’s contents. A missing or rejected spare takes the ordinary preparation path. Registration and installation use the same safeguards either way.

### Turning it off

`git sap cool` waits for any active refill, removes Sap’s local hook and discards unused private stages. It leaves registered worktrees and branches alone. Run it before changing the watched branch or moving the executable. Use `SAP_NO_POOL=1` to bypass prewarming for one invocation.

## Safety limits

Sap targets trusted local repositories on Apple Silicon Macs. It uses copy-on-write clones, so the two checkouts have distinct files. No background service or persistent cache is required.

- **Git compatibility.** Sap [delegates unsupported checkouts to Git](#when-sap-uses-git). When Sap handles the checkout itself, it omits the initial reset reflog entry and `ORIG_HEAD`.
- **Directory cloning.** Apple’s `clonefile(2)` manual discourages directory cloning. Sap limits it to checked flat directories, clones individual files when a directory is ineligible and abandons the stage if the copied directory fails validation. Set `SAP_NO_BULK=1` to disable directory cloning and bypass the pool.
- **Blob verification.** In SHA-1 repositories, Sap computes standard Git blob IDs without Git’s optional SHA1DC collision detection. Set `SAP_NO_CLONE=1` to let Git handle the entire checkout.

### If creation stops

Git can create a branch before it rejects an occupied destination. For `new -b <branch> [<path> [<start-point>]]`, Sap checks the path first. An inferred path must be new. An explicit path can also be an empty directory. Sap rejects symlinks in either case. This check doesn’t reserve the path: if two adds race, check `git sap list` and `git branch --list` before retrying.

Wait for `git sap new` to finish before starting an agent. Installation takes several renames. A crash or `SIGKILL` can leave a partial worktree or a `sap-stage-*` directory inside the source Git directory.

Before registration, Sap can discard its staging directory and let Git take over. After registration, Sap never retries the add or deletes a partial checkout. If installation fails, run `git worktree list` and inspect the destination and staging paths Sap prints before retrying.

## Profile a checkout

```sh
SAP_TRACE=1 git sap new -b demo          # pool hit, refill PID, clone count or Git fallback
SAP_PROFILE=1 git sap new -b timings     # elapsed microseconds per foreground phase
SAP_NO_POOL=1 git sap new -b fresh       # do all preparation in the foreground
SAP_NO_BULK=1 git sap new -b files       # clone files individually
SAP_NO_CLONE=1 git sap new -b plain      # use Git for the entire checkout
```

The [timer](../src/profile.blood) uses a monotonic clock and writes to stderr. `plan` includes directory clones. The worker times overlap and are already included in `workers`. To compare elapsed time, use the phase totals.

Sap uses Blood’s pool width, which defaults to one worker per available logical CPU. It starts at most one file worker per eligible file. Set `BLOOD_THREADS=4` before `git sap new` or the [local benchmark](benchmark.md#run-the-local-benchmark) to override the width. Background refills still use at most two workers.

The plan groups files by directory. Sap divides the list into as many sections as there are file workers, then takes one file from each section in turn. With eight folders of eight files and eight workers, the first eight claims look like this:

```text
Directory order   A1  A2  A3  A4  A5  A6  A7  A8
Interleaved       A1  B1  C1  D1  E1  F1  G1  H1
```

This spreads filesystem work across directories when the layout allows. All workers share one cursor. A worker can claim its next file while another is still verifying a large file.

## Test

From `sap/` on APFS with the [local build tools](#build-locally) and Git 2.54 or later:

```sh
blood check
blood lint --dead --entry sap.main sap
blood test
blood test --engine vm --fuzz 1024 -k 'path scanning'
blood build --release -o git-sap
(
  cd tools || exit
  blood check
  blood lint --dead --entry tools.main tools
  BLOOD_NO_VERDICT_CACHE=1 blood test
)
```

- [Blood tests](../src/sap_tests.blood) exercise index parsing, path checks, blob verification and the exclusive rename syscall. The path validator has a test-only zero-allocation budget. The fuzz run compares it with a split-based reference on generated paths.
- The [finite model](../src/lifecycle_tests.blood) explores a racing writer, cleanup and failed installation for one destination entry. Replacing exclusive rename with ordinary rename must produce a counterexample.
- [Integration tests](../tools/tests) exercise `./git-sap` in disposable repositories. Rebuild the executable first. Disable cached test results because the binary and Git can change independently of the tests.
- [Benchmark tests](../tools/bench) check the fixtures, workload selection, medians and traces. The benchmarks run separately with `blood run --release` in `tools/`.

### Try different command sequences with Tear

The optional [Tear tests](../cli.tear.ts) create a disposable repository per trial. Tear chooses the command order. macOS schedules the processes and file operations.

- `sap-worktrees` makes `feature/auth` and `feature-auth` compete for one folder. It mixes `new`, `add`, edits, restores, removals and reopens.
- `sap-branches` starts a branch at `origin/main` or `HEAD~1`, moves the remote-tracking ref and edits ignored files in either worktree. Reopening must preserve the branch tip and upstream while `--include` copies the current source files. A missing directory must leave no branch, destination or private stage.

Both models check the branches, registered worktrees, file contents and original index after every step.

From `sap/` with Node.js, npm and Bun installed:

```sh
blood build --release -o git-sap
suite=$(mktemp -d)
npm install --prefix "$suite" --ignore-scripts --no-audit --no-fund @anomaly/tear@0.4.0
cp cli.tear.ts "$suite/"
PATH="$PWD:$PATH" "$suite/node_modules/.bin/tear" test "$suite/cli.tear.ts" --seed 731 --runs 64
```

To run one model, add `--test sap-worktrees` or `--test sap-branches`. To replay a failure, replace `--seed 731 --runs 64` with `--test <id> --replay <token> --twice`. The [Tear CLI](https://github.com/anomalyco/tear) prints the ID and token with the failing steps. The integration suite runs without Tear.
