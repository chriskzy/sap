import { assert, choice, expect, host, test, type Choice } from "@anomaly/tear/mbt"
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs"

function repository(dir: string) {
  const base = mkdtempSync(`${realpathSync(dir)}/trial-`)
  const cwd = `${base}/orchard`
  mkdirSync(cwd)
  const env = {
    PATH: process.env.PATH!, HOME: cwd, LC_ALL: "C", GIT_CONFIG_NOSYSTEM: "1",
    GIT_AUTHOR_NAME: "Sap", GIT_AUTHOR_EMAIL: "sap@example.org",
    GIT_COMMITTER_NAME: "Sap", GIT_COMMITTER_EMAIL: "sap@example.org",
    GIT_AUTHOR_DATE: "2026-01-01T00:00:00Z", GIT_COMMITTER_DATE: "2026-01-01T00:00:00Z",
  }
  const run = (...args: string[]) => Bun.spawnSync(["git", ...args], { cwd, env })
  const git = (...args: string[]) => {
    const p = run(...args)
    if (!p.success) throw Error(p.stderr.toString())
    return p.stdout.toString()
  }
  git("init", "--template=", "-q", "-b", "main")
  writeFileSync(`${cwd}/asset`, "unchanged")
  return {
    cwd, git, run,
    close() { rmSync(base, { recursive: true }) },
    commit(note: string) {
      writeFileSync(`${cwd}/note`, note)
      git("add", ".")
      git("commit", "-qm", note)
    },
    dirtySource() {
      writeFileSync(`${cwd}/note`, "staged")
      git("add", "note")
      writeFileSync(`${cwd}/note`, "unstaged")
      const index = readFileSync(`${cwd}/.git/index`)
      return () => readFileSync(`${cwd}/note`, "utf8") === "unstaged" &&
        readFileSync(`${cwd}/.git/index`).equals(index)
    },
  }
}

// Two valid branches compete for the same path, inferred or explicit.
const branches = ["feature/auth", "feature-auth"]
const path = "../orchard-feature-auth"
type Action = { op: "new" | "add" | "reopen", branch: string } | { op: "edit" | "restore" | "remove" }
type State = { created: string[], active: string, dirty: boolean }

function open(dir: string) {
  const { cwd, git, run, commit, dirtySource, close } = repository(dir)
  commit("committed")
  const sourceIntact = dirtySource()
  return {
    close,
    act(a: Action) {
      switch (a.op) {
        case "new": return run("sap", "new", "-b", a.branch).success
        case "add": return run("sap", "add", "-b", a.branch, path).success
        case "reopen": return run("sap", "new", path, a.branch).success
        case "remove": return run("sap", "remove", path).success
        case "restore": return run("-C", path, "restore", "note").success
        case "edit": writeFileSync(`${cwd}/${path}/note`, "edited"); return true
      }
    },
    observe() {
      const refs = git("for-each-ref", "--format=%(refname:short)", "refs/heads").trim().split("\n")
      const list = git("sap", "list", "--porcelain", "-z")
      const note = `${cwd}/${path}/note`
      return {
        branches: refs.sort(),
        active: list.split("\0").filter(s => s.startsWith("branch refs/heads/"))
          .map(s => s.slice("branch refs/heads/".length)).sort(),
        note: existsSync(note) ? readFileSync(note, "utf8") : null,
        sourceIntact: sourceIntact(),
      }
    },
  }
}

const repo = host({
  open: ctx => open(ctx.dataDir),
  close: app => app.close(),
  act: (app, action: Action) => app.act(action),
  observe: app => app.observe(),
})

export default test<Action, State, { repo: typeof repo }>({
  id: "sap-worktrees", maxSteps: 8, hosts: { repo },
  state: () => ({ created: ["main"], active: "", dirty: false }),
  choices({ state: s }) {
    const options: Choice<Action>[] = []
    for (const branch of branches) {
      options.push(choice({ op: "new", branch }), choice({ op: "add", branch }))
    }
    if (s.active) {
      options.push(choice({ op: "remove" }, 3), choice({ op: s.dirty ? "restore" : "edit" }, 3))
    } else {
      for (const branch of branches) {
        if (s.created.includes(branch)) options.push(choice({ op: "reopen", branch }, 3))
      }
    }
    return options
  },
  act(w, a) { w.hosts.repo.send(a) },
  reply({ state: s }, { action: a }, ok) {
    if (a.op === "new" || a.op === "add") {
      expect(ok, "new-branch").toEqual(!s.active && !s.created.includes(a.branch))
      if (ok) { s.created.push(a.branch); s.active = a.branch }
    } else if (a.op === "remove") {
      expect(ok, "protect-edits").toEqual(!s.dirty)
      if (ok) s.active = ""
    } else {
      assert(ok === true, "valid-command")
      if (a.op === "reopen") s.active = a.branch
      else s.dirty = a.op === "edit"
    }
  },
  check({ state: s, snapshots: { repo: actual }, collect }) {
    expect(actual.branches, "branch-retention").toEqual([...s.created].sort())
    expect(actual.active, "listed-branches").toEqual(s.active ? ["main", s.active].sort() : ["main"])
    expect(actual.note, "worktree-contents").toEqual(s.active ? (s.dirty ? "edited" : "committed") : null)
    assert(actual.sourceIntact, "source-intact")
    if (s.dirty) collect("dirty")
    if (s.created.length > 1 && !s.active) collect("removed")
    if (s.created.length === 3) collect("both-branches")
  },
})

// A branch keeps its starting commit. Each checkout gets a fresh copy of the
// invoking worktree's ignored files, even if the upstream has since moved.
type Tip = "base" | "tip"
type BranchAction =
  | { op: "branch", from: "origin/main" | "HEAD~1" }
  | { op: "move-origin", to: Tip }
  | { op: "missing" | "remove" | "reopen" | "change-source" | "change-copy" }
type BranchState = {
  origin: Tip
  branch: { at: Tip, upstream: string } | null
  source: number
  copy: string | null
  rejected: boolean
  last: BranchAction["op"] | null
}

function openBranches(dir: string) {
  const { cwd, git, run, commit, dirtySource, close } = repository(dir)
  writeFileSync(`${cwd}/.gitignore`, "cache/\nmissing/\n")
  commit("base")
  commit("tip")
  const ids = { base: git("rev-parse", "HEAD~1").trim(), tip: git("rev-parse", "HEAD").trim() }
  git("remote", "add", "origin", ".")
  git("update-ref", "refs/remotes/origin/main", ids.base)
  const sourceIntact = dirtySource()
  const source = `${cwd}/cache/data`
  const target = "../topic"
  const copy = `${cwd}/${target}/cache/data`
  mkdirSync(`${cwd}/cache`)
  let version = 0
  writeFileSync(source, String(version))
  return {
    close,
    act(a: BranchAction) {
      switch (a.op) {
        case "branch": return run("sap", "new", "-b", "feature/auth", target, a.from, "--include", "cache").success
        case "move-origin": return run("update-ref", "refs/remotes/origin/main", ids[a.to]).success
        case "missing": {
          const p = run("sap", "new", "-b", "feature/auth", target, "origin/main", "--include=cache", "--include=missing")
          return p.exitCode === 1 && p.stderr.toString().includes("--include") && p.stderr.toString().includes("missing")
        }
        case "remove": return run("sap", "remove", target).success
        case "reopen": return run("sap", "add", "--include=cache/", target, "feature/auth").success
        case "change-source": writeFileSync(source, String(++version)); return true
        case "change-copy": writeFileSync(copy, "local"); return true
      }
    },
    observe() {
      const present = existsSync(`${cwd}/${target}`)
      return {
        ids, present,
        refs: git("for-each-ref", "--format=%(refname:short):%(objectname):%(upstream:short)").trim().split("\n"),
        registered: git("sap", "list", "--porcelain", "-z").split("\0").filter(s => s.startsWith("branch ")),
        note: present ? readFileSync(`${cwd}/${target}/note`, "utf8") : null,
        status: present ? git("-C", target, "status", "--porcelain") : "",
        sourceIntact: sourceIntact(),
        source: readFileSync(source, "utf8"),
        copy: existsSync(copy) ? readFileSync(copy, "utf8") : null,
        stages: readdirSync(`${cwd}/.git`).filter(name => name.startsWith("sap-stage-")),
      }
    },
  }
}

const history = host({
  open: ctx => openBranches(ctx.dataDir),
  close: app => app.close(),
  act: (app, action: BranchAction) => app.act(action),
  observe: app => app.observe(),
})

export const branching = test<BranchAction, BranchState, { repo: typeof history }>({
  id: "sap-branches", maxSteps: 12, hosts: { repo: history },
  state: () => ({ origin: "base", branch: null, source: 0, copy: null, rejected: false, last: null }),
  choices({ state: s }) {
    const options: Choice<BranchAction>[] = [
      choice({ op: "move-origin", to: s.origin === "base" ? "tip" : "base" }, 2),
      choice({ op: "change-source" }, 2),
    ]
    if (s.copy !== null) {
      options.push(choice({ op: "remove" }, 4))
      if (s.copy !== "local") options.push(choice({ op: "change-copy" }, 3))
    } else if (s.branch) {
      options.push(choice({ op: "reopen" }, 5))
    } else {
      options.push(choice({ op: "branch", from: "origin/main" }, 5),
        choice({ op: "branch", from: "HEAD~1" }, 2), choice({ op: "missing" }, 4))
    }
    return options
  },
  act(w, a) { w.hosts.repo.send(a) },
  reply({ state: s }, { action: a }, ok) {
    assert(ok === true, a.op)
    s.last = a.op
    switch (a.op) {
      case "branch":
        s.branch = a.from === "origin/main" ? { at: s.origin, upstream: a.from } : { at: "base", upstream: "" }
        s.copy = String(s.source)
        break
      case "move-origin": s.origin = a.to; break
      case "missing": s.rejected = true; break
      case "remove": s.copy = null; break
      case "reopen": s.copy = String(s.source); break
      case "change-source": s.source++; break
      case "change-copy": s.copy = "local"; break
    }
  },
  check({ state: s, snapshots: { repo: actual }, collect }) {
    const { ids } = actual
    const refs = [`main:${ids.tip}:`, `origin/main:${ids[s.origin]}:`]
    if (s.branch) refs.unshift(`feature/auth:${ids[s.branch.at]}:${s.branch.upstream}`)
    expect(actual.refs, "branch-tips-and-upstreams").toEqual(refs)
    const active = s.copy !== null
    const main = "branch refs/heads/main"
    expect(actual.registered, "registrations").toEqual(active ? [main, "branch refs/heads/feature/auth"] : [main])
    expect(actual.present, "destination").toEqual(active)
    expect(actual.note, "selected-commit").toEqual(active && s.branch ? s.branch.at : null)
    expect(actual.status, "clean-checkout").toEqual("")
    assert(actual.sourceIntact, "source-intact")
    expect(actual.source, "source-cache").toEqual(String(s.source))
    expect(actual.copy, "included-cache").toEqual(s.copy)
    expect(actual.stages, "no-leaked-stage").toEqual([])
    if (s.last === "branch") collect(s.branch?.upstream ? "remote" : "ancestor")
    if (s.last === "branch" && s.rejected) collect("created-after-rejection")
    if (s.last === "reopen" && s.branch?.upstream && s.branch.at !== s.origin) collect("reopened-after-move")
    if (s.last === "change-source" && active) collect("updated-source")
    if (s.last === "change-copy") collect("edited-copy")
  },
})
