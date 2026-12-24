"""Paired, disposable Git/Sap worktree measurements on APFS. Standard library only."""

import argparse
import ctypes
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import random
import resource
import stat
import statistics
import struct
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parent
SAMPLES = {
    "tiny": (32, 1024),
    "source": (2048, 4096),
    "assets": (64, 2 * 1024 * 1024),
}


def environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SAP_"))}
    env.update(
        # Compare complete checkouts. Neither a spare nor a competing refill
        # should affect any of the tools' timing or allocation measurements.
        PATH=f"{ROOT}:{env['PATH']}", LC_ALL="C", SAP_TRACE="1", SAP_NO_POOL="1",
        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Sap", GIT_COMMITTER_NAME="Sap",
        GIT_AUTHOR_EMAIL="sap@example.org", GIT_COMMITTER_EMAIL="sap@example.org",
    )
    return env


ENV = environment()


def git(repo, *args, env=ENV):
    return subprocess.run(["git", *args], env=env, cwd=repo, capture_output=True, check=True)


# Darwin sys/attr.h: ask for private data allocation and clone identity together.
# attrlist uses a 16-bit count and reserved word, followed by five 32-bit groups.
LIBC = ctypes.CDLL(None, use_errno=True)
ATTRS = struct.pack("=HHIIIII", 5, 0, 0, 0, 0, 0, 0x008 | 0x100)


def allocation(path):
    data = ctypes.create_string_buffer(20)
    if LIBC.getattrlist(os.fsencode(path), ATTRS, data, len(data), 0x20):
        raise OSError(ctypes.get_errno(), "getattrlist requires APFS", str(path))
    length, private, clone_id = struct.unpack("=IQQ", data.raw)
    if length != len(data):
        raise RuntimeError(f"Unexpected APFS response for {path}")
    return private, clone_id


def inventory(root):
    for parent, dirs, names in os.walk(root):
        if ".git" in dirs:
            dirs.remove(".git")
        for directory in dirs.copy():
            if (Path(parent) / directory).is_symlink():
                dirs.remove(directory)
                names.append(directory)
        for name in sorted(names):
            path = Path(parent) / name
            yield path.relative_to(root), path


def contents(repo):
    result = {}
    for name, path in inventory(repo):
        if name == Path(".git"):
            continue
        if path.is_symlink():
            result[name] = ("link", os.readlink(path))
        else:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
            result[name] = (path.stat().st_mode & stat.S_IXUSR, digest)
    return result


def measure(source, target, tool, expected, env):
    args = ("worktree", "add") if tool == "git" else ("sap", "new")
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter_ns()
    result = git(source, *args, "--detach", str(target), "HEAD", env=env)
    created = time.perf_counter_ns()
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    status = git(target, "status", "--porcelain=v1", "-z")
    ready = time.perf_counter_ns()
    if status.stdout or contents(target) != expected:
        raise RuntimeError("worktree differs from the clean checkout")
    admin = Path(os.fsdecode(git(target, "rev-parse", "--absolute-git-dir").stdout.rstrip(b"\n")))
    private = shared = 0
    for name, path in inventory(target):
        if path.is_symlink():
            continue
        size, cid = allocation(path)
        private += size
        if name != Path(".git") and cid and cid == allocation(source / name)[1]:
            if path.samefile(source / name):
                raise RuntimeError(f"hard link detected: {name}")
            shared += 1
    private += sum(allocation(p)[0] for _, p in inventory(admin) if not p.is_symlink())
    if tool != "git" and (b"sap: APFS:" not in result.stderr or not shared):
        raise RuntimeError(f"native path required: {result.stderr!r}")
    git(source, "worktree", "remove", str(target))
    return {
        "tool": tool, "create_ms": (created - start) / 1e6, "ready_ms": (ready - start) / 1e6,
        "create_user_ms": (cpu.ru_utime - before.ru_utime) * 1000,
        "create_system_ms": (cpu.ru_stime - before.ru_stime) * 1000,
        "private_bytes": private, "clones": shared,
    }


def fixture(base, name, local):
    source = base / "source"
    if local:
        # A temporary repository borrows local objects. Never register or
        # remove a worktree in the caller's repository.
        git(base, "clone", "--shared", "--quiet", "--", str(local.resolve()), str(source))
        return source
    git(base, "init", "-q", str(source))
    count, size = SAMPLES[name]
    rng = random.Random(731)
    for i in range(count):
        path = source / f"d{i // 32}" / f"sample-{i}.bin"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(rng.randbytes(size))
    git(source, "add", ".")
    git(source, "commit", "-qm", "Fixture")
    return source


def run(name, local, rounds, tools):
    with tempfile.TemporaryDirectory(prefix="sap-bench-") as tmp:
        base = Path(tmp).resolve()
        source = fixture(base, name, local)
        expected = contents(source)
        target = base / "checkout"
        samples = []
        warmup = [measure(source, target, tool, expected, tools[tool]) for tool in reversed(tools)]
        orders = list(itertools.permutations(tools))
        for i in range(rounds):
            for tool in orders[i % len(orders)]:
                samples.append(measure(source, target, tool, expected, tools[tool]))
        if contents(source) != expected:
            raise RuntimeError("source changed")
        for tool in tools:
            rows = [s for s in samples if s["tool"] == tool]
            def median(field):
                return statistics.median(r[field] for r in rows)
            print(f"{name:10} {tool:6} {median('create_ms'):8.1f} ms  {median('ready_ms'):8.1f} ms"
                  f"  {median('create_user_ms'):6.1f} u  {median('create_system_ms'):7.1f} s"
                  f"  {median('private_bytes') / 1024:10,.0f} KiB  {median('clones'):6.0f} clones", flush=True)
        case = {"files": len(expected), "warmup": warmup, "samples": samples}
        if local:
            case["commit"] = git(source, "rev-parse", "HEAD").stdout.decode().strip()
        else:
            case["file_bytes"] = SAMPLES[name][1]
        return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", default=5, type=int)
    parser.add_argument("--repo", type=Path, help="also measure HEAD of this local Git repository")
    parser.add_argument("--baseline", type=Path, help="include a previous executable named git-sap")
    parser.add_argument("--json", type=Path, help="write all measured samples")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    tools = {"git": ENV}
    if args.baseline:
        old = args.baseline.absolute()
        if old.name != "git-sap" or not old.is_file() or not os.access(old, os.X_OK):
            parser.error("--baseline must point to an executable named git-sap")
        tools["before"] = dict(ENV, PATH=f"{old.parent}:{ENV['PATH']}")
    tools["sap"] = ENV
    report = {
        "git": git(ROOT, "--version").stdout.decode().strip(),
        "macos": platform.mac_ver()[0],
        "cpu": subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip(),
        "blood": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "python": platform.python_version(),
        "rounds": args.rounds,
        "blood_threads": ENV.get("BLOOD_THREADS", "auto"),
        "binaries": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                     for name, path in [("sap", ROOT / "git-sap"), ("before", args.baseline)] if path},
        "cases": {},
    }
    print("case       tool      create         ready       create CPU (ms)      private       shared")
    for name in SAMPLES:
        report["cases"][name] = run(name, None, args.rounds, tools)
    if args.repo:
        report["cases"]["local"] = run("local", args.repo, args.rounds, tools)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
