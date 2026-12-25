# Sap benchmarks

[Pulumi demo](#pulumi-docs) · [Other repositories](#time-to-a-clean-worktree) · [Disk space](#disk-space) · [CPU and first status](#creation-and-first-status) · [Profiles](#where-the-time-goes) · [Optimizing Sap](#optimizing-sap) · [Reproduce](../twig-results/README.md)

## Pulumi docs

The [demo](demo.mp4) shows one worktree per tool at `HEAD` in [pulumi/docs](https://github.com/pulumi/docs/tree/430261138aa08539cd598b9269bfe8f82fd49b78) (14,811 files). Each clock includes creation and the first `git status --porcelain --untracked-files=no`. The tools ran separately on an M1 Pro with APFS. The animation lines up their start times and scrolls a sample of filenames to illustrate the pace.

| Tool | Median | Range | Extra disk space |
| --- | ---: | ---: | ---: |
| Git 2.98.0 | 5.11 s | 4.48–5.21 s | 1,230.14 MiB |
| Twig 0.9.0 | 3.41 s | 3.36–3.53 s | 2.05 MiB |
| Sap `aa1b66a0` | **1.38 s** | 1.36–1.42 s | 2.05 MiB |

After one warm-up per tool, we rotated the order for **six rounds** with warm filesystem caches. Sap’s optional prewarming was disabled. Sap finished first in all six rounds. All 21 checkouts passed the [correctness checks](../twig-results/README.md#what-the-harness-checks).

Extra disk space counts private file data, including Git’s worktree administration files. It excludes shared Git history, directory metadata and symlinks. Results vary by repository, machine and run.

[Raw samples](../twig-results/pulumi-demo.json) · [Reproduce the demo](../twig-results/README.md#run-on-macos)

## Time to a clean worktree

This earlier comparison used Git 2.98.0, Twig 0.9.0 and Sap `e47f1df2`, before the [LF optimization](#avoiding-a-second-read-of-lf-text). Git won the two smallest tests and OpenClaw. Sap won Axo, Pulumi and the Linux kernel. Twig kept sharing files when we asked for a specific commit.

The first six rows use the exact trees in [Twig’s macOS benchmark](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/bench/results/readme.json). The last row is `playground`, the local repository where Sap was developed.

Each time covers creation at `HEAD` and the first `git status --porcelain --untracked-files=no`. These are **medians of three warm-cache rounds** on the same M1 Pro. The first two rows time ten worktrees in a row. The others time one. Each repository name links to the samples.

| Checkout | Files | Git | Twig | Sap |
| --- | ---: | ---: | ---: | ---: |
| [Workers starter](../twig-results/workers-starter.json) × 10 | 6 | **494 ms** | 3.01 s | 981 ms |
| [git-twig](../twig-results/git-twig.json) × 10 | 45 | **494 ms** | 3.19 s | 968 ms |
| [Axo](../twig-results/axo.json) | 2,083 | 522 ms | 929 ms | **374 ms** |
| [OpenClaw](../twig-results/openclaw.json) | 65,500 | **11.77 s** | 15.96 s | 15.26 s |
| [Pulumi docs](../twig-results/pulumi.json) | 14,811 | 5.14 s | 3.82 s | **1.70 s** |
| [Linux kernel](../twig-results/linux.json) | 97,371 | 18.20 s | 27.93 s | **11.50 s** |
| [playground](../twig-results/playground.json) | 4,779 | 2.24 s | 1.74 s | **761 ms** |

**How to read the timings.** With three rounds on one Mac, small differences can fall within normal run-to-run variation. Hardware, filesystem caches and background activity can all affect the result. [Try your own repository](#run-the-local-benchmark) for a better estimate.

Sap finished ahead of Twig in **17 of 18 paired rounds** on the six reference trees. OpenClaw was close: Sap ranged from 13.59 to 19.67 s and Twig from 14.66 to 18.27 s. Twig won the third round. The kernel ran on a case-sensitive APFS disk image because some filenames differ only in case.

## Disk space

The figures count private data in regular files, including the new index, after the first status. They exclude directory metadata, symlink storage and shared Git history. The last column counts distinct files with matching nonzero APFS clone IDs. Empty files may have no shared blocks.

| Checkout | Git | Twig | Sap | Shared files, Twig / Sap |
| --- | ---: | ---: | ---: | ---: |
| Workers starter × 10 | 520 KiB | 280 KiB | 240 KiB | 60 / 60 |
| git-twig × 10 | 5,040 KiB | 320 KiB | 280 KiB | 450 / 450 |
| Axo | 29.71 MiB | 280 KiB | 276 KiB | 2,081 / 2,081 |
| OpenClaw | 886.44 MiB | 7.20 MiB | 7.20 MiB | 65,493 / 65,492 |
| Pulumi docs | 1.20 GiB | 2.05 MiB | 2.05 MiB | 14,802 / 14,801 |
| Linux kernel | 1.79 GiB | 10.05 MiB | 10.05 MiB | 97,224 / 97,223 |
| playground | 360.79 MiB | 560 KiB | 580 KiB | 4,699 / 4,693 |

Sap lets Git write `.gitattributes` and paths that need checkout conversions. Twig can verify and share more of those files. In the six-file Workers starter both tools shared every file. The extra 4 KiB per Twig worktree came from `ORIG_HEAD`.

### What changes with a commit ID?

Twig’s [benchmark worker](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/twig-bench/src/bin/twig-real-bench.rs#L1173-L1198) invokes the extension directly and passes a full commit ID. We repeated Pulumi that way, then tried the parent commit on `playground` using the regular CLI. Each cell shows **time to a clean worktree / private file data**.

| Checkout | Git | Twig | Sap |
| --- | ---: | ---: | ---: |
| [Pulumi docs by ID](../twig-results/pulumi-sha.json) | 5.19 s / 1.20 GiB | 4.89 s / 2.05 MiB | 5.56 s / 1.20 GiB |
| [playground `HEAD~1`](../twig-results/previous.json) | 1.36 s / 360.64 MiB | 1.48 s / 556 KiB | 1.44 s / 360.64 MiB |

**The benchmarked Sap build handed both requests to Git**, even though the Pulumi ID pointed to the same commit as `HEAD`. Twig [checks up to five worktrees](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/git-twig/src/donor.rs#L83-L123) for matching files. It shared 14,802 files on Pulumi and 4,678 on the older `playground` checkout. Current Sap builds [share matching files from the invoking worktree](development.md#when-sap-uses-git) for both forms.

## Creation and first status

Each cell under a tool shows **create / first status** in milliseconds. Each median is calculated independently, so the two numbers needn’t add up to the median total. The last column shows CPU seconds during creation, including child processes. Parallel work can use more CPU time than elapsed time.

| Checkout | Git | Twig | Sap | CPU seconds, Twig / Sap |
| --- | ---: | ---: | ---: | ---: |
| Workers starter × 10 | 325 / 169 | 2,867 / 133 | 845 / 160 | 2.39 / 0.69 |
| git-twig × 10 | 341 / 140 | 3,071 / 127 | 849 / 119 | 2.50 / 0.82 |
| Axo | 387 / 134 | 908 / 20 | 343 / 31 | 0.63 / 0.64 |
| OpenClaw | 11,568 / 221 | 15,858 / 99 | 15,107 / 133 | 18.79 / 27.57 |
| Pulumi docs | 4,839 / 323 | 3,779 / 38 | 1,650 / 47 | 6.33 / 4.84 |
| Linux kernel | 17,674 / 528 | 27,828 / 98 | 11,339 / 165 | 18.67 / 21.16 |
| playground | 1,503 / 686 | 1,710 / 31 | 718 / 33 | 2.32 / 1.79 |
| playground `HEAD~1` | 1,292 / 80 | 1,460 / 25 | 1,355 / 45 | 2.20 / 1.27 |
| Pulumi docs by ID | 5,136 / 81 | 4,828 / 49 | 5,270 / 284 | 6.87 / 4.90 |

Twig generally had a faster first status. It [refreshes the installed index and records the reset](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/git-twig/src/lib.rs#L703-L714) during creation. On Linux, Twig also used less CPU despite taking more than twice as long to finish.

## Where the time goes

These are separate diagnostic runs with Git Trace2 enabled. Commands can overlap, so adding their times would count some work twice.

**Small repositories.** On [Workers starter](../twig-results/workers-starter-trace.json), Git launched 2 Git processes, Sap 9 and Twig 39, including the extension launcher. Twig made 13 `rev-parse`, 9 `config` and 4 `check-attr` calls. Sap combined repository queries into two `rev-parse` calls, ran one configuration query alongside the first and read attributes once. That fixed cost repeats for every worktree.

**Large repositories.** Twig can [clone a whole tracked subtree](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/git-twig/src/snapshot.rs#L89-L114), then [balance files by size](https://github.com/leostera/git-twig/blob/4dc8826dd209516cb5a1cbc37642151dbebc84d5/crates/git-twig/src/objects.rs#L50-L87) across four Git hash processes. Sap [batches flat directories](../src/checkout/plan.blood), then workers clone the remaining files and verify every clone. These runs used eight workers and CommonCrypto. Current builds use [Blood’s pool width](development.md#profile-a-checkout) and [hash blobs with Blood’s standard library](../src/checkout/blob.blood). The [SHA-1 safety trade-off](development.md#safety-limits) is unchanged.

| Trace | Twig snapshot | Twig `hash-object`, each of four concurrent processes | Sap planning and directory clones | Sap file workers |
| --- | ---: | ---: | ---: | ---: |
| [Pulumi docs](../twig-results/pulumi-trace.json) | 610 ms | 2.06 s | 230 ms | 970 ms |
| [Linux kernel](../twig-results/linux-trace.json) | 3.04 s | 19.2 s | 1.21 s | 8.02 s |

**Why OpenClaw was different.** Its `* text=auto eol=lf` rule covers virtually every path. In this comparison, both tools verified clones against raw Git blobs, then left Git to decide whether cleaning the files would change their contents. Sap `e47f1df2` spent a median **7.91 s** refreshing the index. [A later change](#avoiding-a-second-read-of-lf-text) addresses that cost.

We recorded a [normal checkout](../twig-results/openclaw-trace.json), then [disabled text conversion](../twig-results/openclaw-raw-trace.json) in a disposable copy. The harness compared both against the original Git checkout. All bytes and modes matched.

| First `git update-index` | Twig | Sap |
| --- | ---: | ---: |
| Repository rules | 6.62 s | 6.66 s |
| `* -text !eol` override | 105 ms | 101 ms |

Sap’s file workers also took 10.59 s in the second run, up from 4.84 s. The total time fell by only 0.60 s in this pair. Disabling conversion changes Git’s behavior and can produce incorrect checkouts in other repositories.

The [inputs and reproduction guide](../twig-results/README.md) includes the pins, invocation styles, checks and commands for all nine workloads and five diagnostic runs.

## Optimizing Sap

### Spreading file work across directories

On Pulumi docs, eight consecutive file claims used to span 1.94 directories on average. With [interleaving](development.md#profile-a-checkout), all 14,803 groups of eight consecutive claims spanned eight directories. This may reduce contention on APFS. Workers can still finish in any order.

The table compares directory order with interleaving. Both Blood 0.0.23 release builds used eight workers on the same M1 Pro with the [same inputs](../twig-results/README.md). We alternated which build ran first over eight warm-cache rounds per repository, with profiling on and prewarming off. On Pulumi we ran 12 more rounds, adding a third build and testing all six orders twice.

| Checkout | Median creation plus first status, before → after | Median time saved per pair | Faster rounds |
| --- | ---: | ---: | ---: |
| Pulumi docs | 1,472.6 ms → 1,369.1 ms | 100.5 ms | 19/20 |
| Axo | 261.8 ms → 248.5 ms | 9.1 ms | 6/8 |
| `playground` | 592.4 ms → 574.7 ms | 12.4 ms | 7/8 |

We calculated savings within each round before taking the median. On Pulumi the file worker phase alone saved a median 96.1 ms per pair. On Axo one of the six wins was less than 0.1 ms.

The third build was a prototype that copied jobs into a second list, interleaving 12 sections. Computing each position as needed with one section per worker was faster in 9 of 12 rounds and avoids that allocation.

All 84 timed worktrees and nine warm-ups passed the [same checks](../twig-results/README.md#what-the-harness-checks). All builds shared the same number of files and used the same private space on each repository.

### Avoiding a second read of LF text

Sap used to leave the index’s stat fields empty for every clone subject to LF normalization. That made `git update-index` read those files again. Sap now checks for carriage returns while [hashing the clone](../src/checkout/blob.blood). If the bytes match the commit and there are no carriage returns, LF normalization can’t change the file. Sap fills the stat fields. Git still checks files containing carriage returns and handles other conversions.

We compared release builds before and after this change on the same M1 Pro. Each row gives the median of four warm-cache rounds, alternating which build went first. **Ready** includes `git sap new --detach <path> HEAD` and the first `git status --porcelain --untracked-files=no`. The refresh is part of that time.

| Checkout | Index refresh, before → after | Ready, before → after | Speedup | Private file data, both |
| --- | ---: | ---: | ---: | ---: |
| OpenClaw | 6.51 s → 323 ms | 12.01 s → 5.76 s | 2.09× | 7.20 MiB |
| Pulumi docs | 180 ms → 35 ms | 1.55 s → 1.40 s | 1.10× | 2.05 MiB |
| Synthetic LF-only CSV | 1.36 s → 7.8 ms | 1,497 ms → 147 ms | 10.21× | 32 KiB |

The synthetic case isolates the cost of the second read: 64 generated CSV files of 5.5 MiB each, in two directories, with `* text=auto eol=lf`. The refresh took 91% of the original time. On OpenClaw it took 54%, and on Pulumi just 12%. The two real repositories used the [same pinned commits and checkout checks](../twig-results/README.md#what-the-harness-checks) as above. All 24 timed worktrees and six warm-ups matched Git. The number of shared files stayed the same in every pair.

### Earlier worker and cloning changes

An earlier experiment compared Git, the original Sap binary and the optimized build. It used `playground` at `93f86f2d` and `git status --porcelain=v1 -z`, which includes untracked files. The tables above use a newer `playground` commit for `HEAD` and skip the untracked scan.

The original Sap divided the file count evenly among six workers. On `playground`, the busiest got 97 MiB and the lightest got 33 MiB. Each finished cloning its batch before starting Git to verify it. The new workers take one file at a time and verify it as they go.

### Creation plus first status

Medians in milliseconds over six rounds, one for each possible ordering of the three commands.

| Checkout | Git | Original Sap | Sap | Reduction vs original |
| --- | ---: | ---: | ---: | ---: |
| 32 × 1 KiB | **36.0** | 113.8 | 77.3 | 32% |
| 2,048 × 4 KiB | 409.3 | 379.6 | **194.1** | 49% |
| 64 × 2 MiB | 479.3 | 235.0 | **110.2** | 53% |
| `playground` at `93f86f2d` | 1,954.6 | 1,268.9 | **612.3** | 52% |

### Creation alone

Both Sap builds shared the same number of files and used the same private space on every fixture. Creation times are in milliseconds. Space was measured after status.

| Checkout | Git | Original Sap | Sap | Private file data, Git → Sap | Shared files |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32 × 1 KiB | **25.7** | 102.0 | 67.7 | 156 → 24 KiB | 32 |
| 2,048 × 4 KiB | 333.0 | 361.9 | **173.9** | 8,392 → 196 KiB | 2,048 |
| 64 × 2 MiB | 127.3 | 224.1 | **98.0** | 131,104 → 28 KiB | 64 |
| `playground` | 1,216.3 | 1,199.0 | **540.7** | 369,292 → 572 KiB | 4,673 |

On `playground`, almost all the improvement came during creation. First status took 69.8 ms before and 71.1 ms after. Creation CPU fell 44%, from 3.19 to 1.78 CPU-seconds. Git used 1.19. Sap spent 238 ms in user code and 1,549 ms in the kernel (separate medians).

### What helped

These exploratory trials ran the executables directly with profiling enabled. Each median includes the first status.

- **Work distribution and hashing.** Streaming paths to eight Git processes took 1,018 ms on `playground`. Blood workers claiming one file at a time and using CommonCrypto took 799 ms in the same three-round trial. User CPU during creation fell from 1,065 to 248 ms.
- **Directory cloning.** In four rounds with eight workers, individual clones took 284 ms for the 2,048-file fixture. Batching eligible directories took 175 ms. On `playground` the same change reduced 788 ms to 673 ms. Sap also overlaps the repository and config queries and skips an extra disk flush for the intermediate index that Git replaces.
- **Tuning.** The 128 MiB fixture took 121 ms with memory mapping and 101 ms with buffered reads. Raising the requested thread count from 8 to 12 or 16 gave no consistent benefit. `--opt 3 --lto thin` gave mixed results, so we kept the ordinary Blood release build.

### Run the local benchmark

After [building locally](development.md#build-locally), run these from `sap/` on APFS:

```sh
cd tools
blood run --release
blood run --release -- --rounds 6 --repo /path/to/your/repo --json my-runs.json
```

The default run covers only the synthetic fixtures. `--repo` adds a temporary clone of the supplied repository’s current `HEAD`. To compare two releases, save the old executable as `git-sap` in another directory and pass `--baseline /path/to/old/git-sap`. Choose a new file for `--json`. The [saved results](../benchmarks.json) include both binary checksums.

The [harness](../tools/bench/local.blood) uses deterministic pseudorandom file contents and the same APFS allocation method as the [Twig comparison](../twig-results/README.md). It starts a fresh process for every command, checks the source and destination and rejects Sap runs that fall back or share nothing. Filesystem caches stay warm. The initial `playground` run took 652 ms and was excluded. Measured runs ranged from 594 to 634 ms.
