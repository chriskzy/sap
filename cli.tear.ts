// Two valid branches compete for the same path, inferred or explicit.
import { assert, choice, expect, host, test, type Choice } from "@anomaly/tear/mbt"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs"

const branches = ["feature/auth", "feature-auth"]
const path = "../orchard-feature-auth"
type Action = { op: "new" | "add" | "reopen", branch: string } | { op: "edit" | "restore" | "remove" }
type State = { created: string[], active: string, dirty: boolean }

function open(dir: string) {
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
  writeFileSync(`${cwd}/note`, "committed")
  writeFileSync(`${cwd}/asset`, "unchanged")
  git("add", ".")
  git("commit", "-qm", "base")
  writeFileSync(`${cwd}/note`, "staged")
  git("add", "note")
  writeFileSync(`${cwd}/note`, "unstaged")
  const index = readFileSync(`${cwd}/.git/index`)
  return {
    close() { rmSync(base, { recursive: true }) },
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
        sourceIntact: readFileSync(`${cwd}/note`, "utf8") === "unstaged" &&
          readFileSync(`${cwd}/.git/index`).equals(index),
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
