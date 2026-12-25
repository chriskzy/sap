# Reproduce the Git, Twig and Sap benchmarks

[Results and analysis](../docs/benchmark.md) · [Benchmark code](../tools/bench/twig.blood) · [Run on macOS](#run-on-macos) · [Linux kernel](#linux-kernel)

All three tools ran on an Apple M1 Pro (six performance and two efficiency cores) with macOS 27.3.1, APFS and Git 2.98.0. Both Sap builds used Blood 0.0.19. Twig 0.9.0 was built from [4dc8826d](https://github.com/leostera/git-twig/tree/4dc8826dd209516cb5a1cbc37642151dbebc84d5) with Rust 1.100.1.

- **[README demo](pulumi-demo.json):** six rounds on Pulumi with Sap `aa1b66a0`. The harness disables prewarming with `SAP_NO_POOL=1`. All 18 measured worktrees and three warm-ups passed.
- **[Earlier comparison](../docs/benchmark.md#time-to-a-clean-worktree):** three rounds per workload with Sap `e47f1df2`. All 243 measured worktrees and 27 warm-ups passed.

The Sap revisions identify builds from the original development repository. The reports include the SHA-256 checksums of the Sap and Twig executables.

## Inputs and samples

The six public inputs match the Git tree IDs from [Twig’s published 0.6.0 comparison](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/bench/results/readme.json). Twig publishes the [Workers starter files](https://github.com/leostera/git-twig/tree/4dc8826dd209516cb5a1cbc37642151dbebc84d5/bench/fixtures/workers-starter) inside its repository. The harness wraps that same tree in a deterministic standalone commit. The other five public inputs use the published commits. The git-twig **input** predates the Twig **executable**.

| Samples | Target commit | Tree | Worktrees per round |
| --- | --- | --- | ---: |
| [Workers starter](workers-starter.json) | `7c92b765` | `d4e01b1b` | 10 |
| [git-twig](git-twig.json) | `96c43950` | `efa8b786` | 10 |
| [Axo](axo.json) | `67af816b` | `67592088` | 1 |
| [OpenClaw](openclaw.json) | `410c0dda` | `16be5eb7` | 1 |
| [Pulumi docs](pulumi.json) | `43026113` | `56771086` | 1 |
| [Linux kernel](linux.json) | `23c62304` | `78c11a69` | 1 |
| [playground](playground.json) | `e47f1df2` | `62cd798b` | 1 |
| [playground `HEAD~1`](previous.json) | `93f86f2d` | `2039e2e9` | 1 |
| [Pulumi docs by ID](pulumi-sha.json) | `43026113` | `56771086` | 1 |

The main comparison calls each tool through Git with the same `HEAD` argument:

```sh
git worktree add --detach <destination> HEAD
git twig new --detach <destination> HEAD
git sap new --detach <destination> HEAD
```

`--published-cli` follows [Twig’s Rust worker](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/twig-bench/src/bin/twig-real-bench.rs#L1173-L1198). It calls `git-twig` and `git-sap` directly and gives all three tools the full commit ID. `previous` keeps Git’s extension launcher and changes the start point to `HEAD~1`.

## What the harness checks

Each case uses a disposable clean checkout borrowing objects from the cache or local repository. Public inputs use shallow pins. History and pack layout can affect Git’s cost. The harness reads the source before measuring, leaves filesystem caches warm and checks the source again after the last round. It never registers a worktree in the input repository.

- **Time.** One warm-up per tool. For every three measured rounds, each tool runs first, second and third once. Each command starts a fresh process. The harness creates all worktrees in a batch sequentially, then runs `git status --porcelain --untracked-files=no` once per worktree. Each metric has its own median.
- **Correctness.** Outside the timer, the harness compares `HEAD`, all paths, SHA-256 file hashes, executable bits and symlink targets against a clean Git checkout. It rejects hard links to the source, records fallback separately and requires evidence of sharing on native runs.
- **Space.** After status, the harness sums Darwin `ATTR_CMNEXT_PRIVATESIZE` over regular files in each checkout and its Git administrative directory. Private file data excludes filesystem metadata, directories, symlink storage and shared Git history. Twig’s published table measures volume growth, which includes other costs.
- **CPU.** `user_ms` and `system_ms` come from child-process `getrusage` deltas during creation and include Git subprocesses. Times, private bytes and clone counts are batch totals. `verified`, `git_written` and `hash_workers` within a sample describe one creation. The top-level `verified` flag records completion of the checks.

`SAP_PROFILE`, `SAP_TRACE` and `TWIG_TRACE` are enabled throughout. `--diagnose` records one additional checkout per tool with Git Trace2 enabled, outside the medians. See [Workers starter](workers-starter-trace.json), [OpenClaw](openclaw-trace.json), [OpenClaw with conversion disabled](openclaw-raw-trace.json), [Pulumi docs](pulumi-trace.json) and [Linux](linux-trace.json). Each `git_commands_ms` array contains durations reported by Git. Parallel and nested commands overlap. A `null` duration means [Twig terminated `cat-file`](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/git-twig/src/objects.rs#L313-L318) before it could record an exit.

## Run on macOS

Start in `sap/` on APFS with [Sap’s build tools](../README.md#build-on-macos), Git with `clone --revision` and Rust/Cargo. The harness downloads missing public inputs into the cache and removes the disposable working copies. Reuse the cache for later runs and choose a new output directory to avoid overwriting samples.

```sh
blood pkg fetch
blood build --release -o git-sap
cache=$(mktemp -d "${TMPDIR:-/tmp}/sap-twig.XXXXXX")
git clone --depth=1 --no-tags --revision=4dc8826dd209516cb5a1cbc37642151dbebc84d5 \
  https://github.com/leostera/git-twig.git "$cache/twig"
cargo build --manifest-path "$cache/twig/Cargo.toml" --target-dir "$cache/twig/target" \
  --release --locked -p git-twig
cd tools
```

For the [ten-second demo](../docs/benchmark.md#pulumi-docs), run:

```sh
blood run --release -- twig --cache "$cache" --out "$cache/demo" --only pulumi --rounds 6
```

For the broader comparison, run the following with your current build. The two historical `playground` cases are optional and require a copy of the original development repository containing `e47f1df2` and its parent at `$cache/playground`.

```sh
blood run --release -- twig --cache "$cache" --out "$cache/results" \
  --only workers-starter git-twig axo openclaw pulumi
blood run --release -- twig --cache "$cache" --out "$cache/results" \
  --only pulumi --published-cli
blood run --release -- twig --cache "$cache" --out "$cache/results" \
  --only workers-starter openclaw openclaw-raw pulumi --diagnose
```

The `openclaw-raw` control sets `* -text !eol` in the disposable repository’s `.git/info/attributes` after recording the original clean checkout. It leaves the cached repository and tracked files alone.

## Linux kernel

Use an existing case-sensitive APFS volume or create a temporary one in the same shell:

```sh
hdiutil create -quiet -size 32g -type SPARSEBUNDLE -fs 'Case-sensitive APFS' \
  -volname SapTwigBench -nospotlight "$cache/kernel.sparsebundle"
mkdir "$cache/volume"
hdiutil attach -nobrowse -owners on -mountpoint "$cache/volume" "$cache/kernel.sparsebundle"
touch "$cache/volume/.metadata_never_index"
blood run --release -- twig --cache "$cache" --out "$cache/results" \
  --linux-root "$cache/volume" --only linux
blood run --release -- twig --cache "$cache" --out "$cache/results" \
  --linux-root "$cache/volume" --only linux --diagnose
hdiutil detach "$cache/volume"
```

The detached disk image is disposable. The cached clones and JSON reports remain in `$cache`.
