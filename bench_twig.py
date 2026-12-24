"""Compare Git, git-twig and Sap on Twig's pinned macOS reference trees."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import resource
import stat
import statistics
import subprocess
import tempfile
import time

from bench import ROOT, allocation, environment


# The executable and the repository named "git-twig" are different revisions.
# See bench/results/readme.json and bench/catalog/workers-starter-2026-11-15.json
# at the pinned upstream commit.
TWIG = "4dc8826dd209516cb5a1cbc37642151dbebc84d5"
WORKERS_TREE = "d4e01b1be340f6770de5b6b6e4bbcc090312b1aa"
PLAYGROUND = "e47f1df26c87800f7d8d7a5e70251b991ca9fc9d"
PINS = {
    "git-twig": ("leostera/git-twig", "96c43950e4c0d8524de4ad53157c136eb222d39c", 45),
    "axo": ("leostera/axo", "67af816be26633039e8507d93d577b2073d6f5fd", 2083),
    "openclaw": ("openclaw/openclaw", "410c0dda40702e25263b49b8b7d0786a5e49e366", 65500),
    "pulumi": ("pulumi/docs", "430261138aa08539cd598b9269bfe8f82fd49b78", 14811),
    "linux": ("torvalds/linux", "23c62304dde29abe92013d85910d03a77dada35d", 97371),
}
CASES = ["workers-starter", *PINS]
COMMANDS = {"git": ["worktree", "add"], "twig": ["twig", "new"], "sap": ["sap", "new"]}
ENV = {k: v for k, v in environment().items() if not k.startswith(("TWIG_", "BLOOD_"))}
ENV.update(TWIG_TRACE="1", SAP_PROFILE="1", GIT_TERMINAL_PROMPT="0", GIT_TEMPLATE_DIR="")


def run(cwd, *args, env=ENV):
    p = subprocess.run(args, env=env, cwd=cwd, capture_output=True)
    if p.returncode:
        raise RuntimeError(f"{args}: {p.stderr.decode(errors='replace')[-1600:]}")
    return p


def git(cwd, *args, env=ENV):
    return run(cwd, "git", *args, env=env)


def rev(repo, spec="HEAD"):
    return git(repo, "rev-parse", "--verify", spec).stdout.decode().strip()


def inputs(cache, name):
    if name == "workers-starter":
        upstream = cache / "twig"
        if rev(upstream, "HEAD:bench/fixtures/workers-starter") != WORKERS_TREE:
            raise RuntimeError("Workers starter tree mismatch")
        # Upstream publishes the six files and tree, not the standalone commit.
        return upstream, WORKERS_TREE, 6
    if name in ("playground", "previous"):
        repo = cache / "playground"
        if not repo.is_dir():
            raise RuntimeError(f"{name} requires the original development repository at {repo}")
        return repo, PLAYGROUND, 4779 if name == "playground" else 4758
    if name == "openclaw-raw":
        name = "openclaw"
    project, commit, count = PINS[name]
    repo = cache / name
    if not repo.exists():
        git(cache, "clone", "--quiet", "--no-checkout", "--no-tags", "--depth=1",
            f"--revision={commit}", f"https://github.com/{project}.git", name)
    if rev(repo) != commit:
        raise RuntimeError(f"{repo}: expected {commit}")
    return repo, commit, count


def seed(base, directory, source, commit):
    dest = base / directory
    git(base, "init", "-q", "--template=", dest)
    db = Path(os.fsdecode(git(source, "rev-parse", "--path-format=absolute",
                              "--git-common-dir").stdout.rstrip(b"\n")))
    (dest / ".git/objects/info/alternates").write_text(f"{db}/objects\n")
    if (db / "shallow").exists():
        (dest / ".git/shallow").write_bytes((db / "shallow").read_bytes())
    if commit == WORKERS_TREE:
        date = "2026-11-15T18:15:31Z"
        commit = git(dest, "commit-tree", commit, "-m", "Workers starter",
                     env=dict(ENV, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)).stdout.decode().strip()
    git(dest, "checkout", "-q", "--detach", commit)
    return dest


def files(root, prefix=""):
    with os.scandir(root / prefix) as entries:
        for item in entries:
            if not prefix and item.name == ".git":
                continue
            relative = prefix + item.name
            if item.is_dir(follow_symlinks=False):
                yield from files(root, relative + "/")
            else:
                yield relative, item


def inspect(root, expected=None, donors=None):
    """Compare every file outside the timer, including untracked extras."""
    data, origins = {}, {}
    private = shared = logical = 0
    for path, entry in files(root):
        if entry.is_symlink():
            fingerprint = ("link", os.readlink(entry.path))
        else:
            st = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError(f"unexpected file type: {path}")
            with open(entry.path, "rb") as f:
                digest = hashlib.file_digest(f, "sha256").digest()
            fingerprint = (st.st_mode & stat.S_IXUSR, digest)
            logical += st.st_size
            size, cid = allocation(entry.path)
            private += size
            if donors is not None and path in donors:
                ino, old_id = donors[path]
                if st.st_ino == ino:
                    raise RuntimeError(f"hard link: {path}")
                shared += int(cid != 0 and old_id == cid)
            if expected is None:
                origins[path] = (st.st_ino, cid)
        if expected is not None and expected.get(path) != fingerprint:
            raise RuntimeError(f"different or extra path: {path}")
        data[path] = fingerprint
    if expected is not None and len(data) != len(expected):
        raise RuntimeError(f"missing path: {next(iter(expected.keys() - data.keys()))}")
    return data, origins, logical, private, shared


def trace(tool, stderr):
    if tool == "git":
        return {"backend": "git"}, {}
    lines = stderr.decode(errors="replace")
    if tool == "sap":
        match = re.search(r"APFS: (\d+) cloned, (\d+) written by Git \(attempted (\d+)", lines)
        if match:
            timing = {k: int(v) / 1000 for k, v in re.findall(r"time ([\w-]+) (\d+) us", lines)}
            return {"backend": "apfs", "verified": int(match[1]), "git_written": int(match[2]),
                    "bulk_candidates": int(match[3])}, timing
    elif "CoW: verified tracked files" in lines:
        phases = re.search(r"snapshot ([\d.]+)s; raw verification/repair ([\d.]+)s; total ([\d.]+)s", lines)
        if not phases:
            raise RuntimeError("missing Twig preparation timings")
        fields = {"verified": r"checkout: (\d+) verified", "git_written": r"(\d+) Git-written paths",
                  "directory_clones": r"APFS directory clones: (\d+)", "hash_workers": r"(\d+) Git hash workers"}
        counts = {k: int(m[1]) for k, pattern in fields.items() if (m := re.search(pattern, lines))}
        timing = {k: float(v) * 1000 for k, v in zip(("snapshot", "verify", "prepare"), phases.groups())}
        return {"backend": "apfs", **counts}, timing
    reason = next((line for line in lines.splitlines() if "worktree add (" in line or "stock Git:" in line), "")
    if not reason:
        raise RuntimeError(f"no backend diagnostic: {lines[-400:]}")
    return {"backend": "fallback", "reason": reason}, {}


def create(src, tool, dest, revision, direct, env):
    # Twig's worker invokes the candidate executable directly at a full SHA.
    # The ordinary CLI comparison goes through Git's extension dispatcher.
    if direct and tool != "git":
        cmd = [f"git-{tool}", "new"]
    else:
        cmd = ["git", *COMMANDS[tool]]
    return run(src, *cmd, "--detach", dest, revision, env=env)


def command_times(log):
    """Git processes can overlap; retain individual elapsed times, never add them."""
    starts, names, times = set(), {}, {}
    with log.open() as stream:
        for line in stream:
            e = json.loads(line)
            sid = e["sid"]
            if e["event"] == "start":
                starts.add(sid)
            elif e["event"] == "cmd_name":
                names[sid] = e["name"]
            elif e["event"] == "exit":
                times[sid] = round(e["t_abs"] * 1000, 3)
    # Twig kills its long-lived `cat-file --batch` after verifying symlinks.
    # That process has a start event but cannot emit a Trace2 exit time.
    missing = starts - times.keys()
    if not starts or starts != names.keys() or any(names[s] != "cat-file" for s in missing):
        raise RuntimeError("incomplete Git Trace2 command log")
    commands = {}
    for sid, name in names.items():
        commands.setdefault(name, []).append(times.get(sid))
    return commands


def cohort(src, tool, count, report, expected, donors):
    log = src.parent / f"{tool}.jsonl" if report.get("trace2") else None
    destinations = [src.parent / f"w-{i}" for i in range(count)]
    env = dict(ENV, GIT_TRACE2_EVENT=str(log)) if log else ENV
    calls = []
    start_cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter_ns()
    for dest in destinations:
        calls.append(create(src, tool, dest, report["revision"], report.get("direct"), env))
    create_ms = (time.perf_counter_ns() - start) / 1e6
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter_ns()
    for dest in destinations:
        if git(dest, "status", "--porcelain", "--untracked-files=no").stdout:
            raise RuntimeError(f"{tool}: dirty worktree")
    status = (time.perf_counter_ns() - start) / 1e6
    details, phases = zip(*(trace(tool, p.stderr) for p in calls))
    if any(d != details[0] for d in details):
        raise RuntimeError(f"mixed checkout diagnostics: {details}")
    space = clones = 0
    for dest in destinations:
        if rev(dest) != report["target"]:
            raise RuntimeError(f"{tool}: wrong HEAD")
        _, _, _, private, shared = inspect(dest, expected, donors)
        admin = Path(os.fsdecode(git(dest, "rev-parse", "--absolute-git-dir").stdout.strip()))
        space += private + allocation(dest / ".git")[0] + sum(
            allocation(e.path)[0] for _, e in files(admin) if not e.is_symlink())
        clones += shared
    if details[0]["backend"] == "apfs" and not clones:
        raise RuntimeError(f"{tool}: no shared files")
    for dest in destinations:
        git(src, "worktree", "remove", "--force", dest)
    if log:
        details[0]["git_commands_ms"] = command_times(log)
    return dict(tool=tool, create_ms=round(create_ms, 3), status_ms=round(status, 3),
                ready_ms=round(create_ms + status, 3), private_bytes=space, clones=clones,
                user_ms=round((cpu.ru_utime - start_cpu.ru_utime) * 1000, 3),
                system_ms=round((cpu.ru_stime - start_cpu.ru_stime) * 1000, 3),
                phases_ms={key: round(sum(d[key] for d in phases), 3) for key in phases[0]},
                **details[0])


def measure(base, name, pin, out, meta, options):
    repo, commit, n = pin
    src = seed(base, "seed", repo, commit)
    rounds = 1 if options.diagnose else options.rounds
    count = 10 if not options.diagnose and name in ("workers-starter", "git-twig") else 1
    revision = "HEAD~1" if name == "previous" else "HEAD"
    target = rev(src, revision)
    if options.published_cli:
        revision = target
    baseline, donors, logical, _, _ = inspect(src)
    expected = baseline
    if name == "openclaw-raw":
        # Control: compare to the *original* checkout, including .gitattributes.
        # Change only the disposable Git directory after fingerprinting the tree.
        (src / ".git/info").mkdir(exist_ok=True)
        (src / ".git/info/attributes").write_text("* -text !eol\n")
        attrs = git(src, "check-attr", "-z", "text", "eol", "--", "README.md").stdout
        if attrs.split(b"\0")[2::3] != [b"unset", b"unspecified"]:
            raise RuntimeError("OpenClaw attribute override did not take effect")
    if name == "previous":
        expected, _, logical, _, _ = inspect(seed(base, "oracle", repo, target))
    if len(expected) != n or len(git(src, "ls-tree", "-r", "-z", target).stdout.split(b"\0")) - 1 != n:
        raise RuntimeError(f"{name}: expected {n} paths; checkout has {len(expected)}")
    samples = []
    report = dict(**meta, name=name, source=rev(src), target=target, tree=rev(src, f"{target}^{{tree}}"),
                  revision=revision, files=n, logical_bytes=logical, worktrees=count, rounds=rounds,
                  warmup=[], samples=samples)
    if options.published_cli:
        report["direct"] = True
    if options.diagnose:
        report["trace2"] = True
    tools = list(COMMANDS)
    for i in range(0 if options.diagnose else -1, rounds):
        for tool in tools[i % 3:] + tools[:i % 3]:
            sample = cohort(src, tool, 1 if i < 0 else count, report, expected, donors)
            print(name, i + 1, tool, sample["backend"], sample["ready_ms"], "ms", flush=True)
            (report["warmup"] if i < 0 else samples).append(sample)
            out.write_text(json.dumps(report, indent=2) + "\n")
    inspect(src, baseline)
    for tool in tools:
        rows = [s for s in samples if s["tool"] == tool]
        print(f"{name:16} {tool:4}", *(f"{statistics.median(s[key] for s in rows):,.1f}" for key in
              ("create_ms", "status_ms", "ready_ms", "private_bytes", "clones")), flush=True)
    report["verified"] = True
    out.write_text(json.dumps(report, indent=2) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True, help="contains twig/ and cached reference repositories")
    p.add_argument("--linux-root", type=Path, help="mount point of a case-sensitive APFS volume")
    p.add_argument("--out", type=Path, required=True, help="directory for one JSON per workload")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--only", nargs="+", choices=[*CASES, "openclaw-raw", "playground", "previous"],
                   help="default: public inputs, including Linux only with --linux-root")
    p.add_argument("--published-cli", action="store_true",
                   help="invoke extensions directly with the full commit ID, as in Twig's Rust worker")
    p.add_argument("--diagnose", action="store_true",
                   help="separate diagnostic run: one create per tool with Git Trace2 command timings")
    a = p.parse_args()
    cache = a.cache.resolve()
    if a.only is None:
        a.only = [name for name in CASES if name != "linux" or a.linux_root]
    if a.rounds < 1:
        p.error("--rounds must be positive")
    if "linux" in a.only and not a.linux_root:
        p.error("--linux-root required for the Linux kernel")
    if rev(cache / "twig") != TWIG:
        p.error("wrong Twig source revision")
    twig = cache / "twig/target/release/git-twig"
    ENV["PATH"] = f"{twig.parent}:{ENV['PATH']}"
    meta = dict(twig_revision=TWIG, twig_version=git(cache, "twig", "--version").stdout.decode().strip(),
                git=git(cache, "--version").stdout.decode().strip(), macos=platform.mac_ver()[0],
                cpu=subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip(),
                sha256={s: hashlib.sha256(path.read_bytes()).hexdigest()
                        for s, path in [("sap", ROOT / "git-sap"), ("twig", twig)]})
    a.out.mkdir(parents=True, exist_ok=True)
    pins = {name: inputs(cache, name) for name in a.only}
    for name in a.only:
        suffix = "-sha" if a.published_cli else ""
        if a.diagnose:
            suffix += "-trace"
        out = a.out / f"{name}{suffix}.json"
        if out.exists():
            p.error(f"refusing to overwrite {out}")
        root = a.linux_root.resolve() if name == "linux" else cache
        with tempfile.TemporaryDirectory(prefix="pair-", dir=root) as tmp:
            base = Path(tmp)
            if name == "linux":
                (base / "case").touch()
                if (base / "CASE").exists():
                    p.error("the Linux tree requires a case-sensitive filesystem")
            measure(base, name, pins[name], out, meta, a)


if __name__ == "__main__":
    main()
