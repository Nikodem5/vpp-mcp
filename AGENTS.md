# AGENTS.md

vpp-mcp is a Python MCP server (FastMCP, stdio) that reads and edits Visual Paradigm `.vpp` files. A `.vpp` is a SQLite database; its `DEFINITION` columns hold VP's own text notation. Module map and setup: `README.md`, `CONTRIBUTING.md`.

## Verify

Run these before reporting any change as done, and paste the result counts:

```
python -m pytest -v -rs
python -m flake8 --select=F401,F821,F822,F823,F841 vpp_mcp tests
```

Tests use the synthetic `.vpp` built by `tests/conftest.py`. Tests marked `sample` skip unless `VPP_SAMPLE` points at a real project; a run is green when the only skips are `sample` tests.

## The `.vpp` format

Read `docs/format-class-model.md` or `docs/format-sequence-diagrams.md` before touching code that writes files. VP itself is the only real check; tests and `vpp_mcp/verify.py` catch structure, not whether VP opens the file.

- **Format scope**: write only forms already documented in `docs/` or already produced by the code. When a task seems to need a new form (a new key, actionType, shape type), report it and stop; the maintainer verifies it in VP first.
- **Edit in place**: when copying or changing a VP definition, overwrite existing keys and keep their order. Keep every key VP wrote (e.g. set `interfaceBall=F`, never remove it). List any key you remove in your report.
- Return messages from tools are user-facing and in Polish by default. When behaviour changes (an error becomes a skip, a fallback kicks in), the returned message says so.
- Pattern role labels default to Polish; tests asserting English labels pass `language: "en"`.

## Environment gotchas (Windows dev machine)

- `core.autocrlf=true`: the index is LF, the working tree CRLF. Scripts that parse repo files must handle `\r\n`.
- A `.vpp` cannot be overwritten or deleted while a `Project`/`sqlite3` connection to it is open (`PermissionError`). Close connections first.
- Git Bash rewrites paths: quote `git show ref:path` arguments or use `MSYS_NO_PATHCONV=1`.
- `pip install -e ".[dev]"` may fail removing an old user-site install (WinError 2/5). If `python -c "import vpp_mcp"` and the tests still run from the checkout, note it and carry on.
- `HANDOFF.md` and other untracked planning files stay untracked; leave them out of commits.

## Commits and PRs

- Branch from `main`; `main` is protected, so everything lands via PR. One focused change per PR, with what changed, why, and how it was verified.
- Authorship stays with the maintainer: no AI co-author trailers or "generated with" lines in commits, PRs, code or docs.
- Merge only after the maintainer (or the orchestrating agent, on the maintainer's go-ahead) approves and CI is green.
- Stacked PRs (based on another PR's branch): before merging the base PR, retarget the stacked one with `gh pr edit N --base main`. Deleting a base branch makes GitHub close every PR still targeting it, and a closed PR with a deleted base cannot be reopened.

## Multi-agent work

The orchestrating agent coordinates and reviews; it does not edit code. Subagents implement, run the Verify commands, report back, then push, open the PR, and merge once approved.

- DeepSeek subagents use `deepseek/deepseek-flash` (provider `pi`), never the Pro model.
- Give each subagent an explicit file boundary; two subagents never own the same file.
- Every brief contains: the exact Verify commands; the environment gotchas above; only file, helper and branch names checked to exist at the base commit; an exact target state ("set X, keep Y") rather than example lists; the Format scope and Edit in place rules.
- Every final report has an **Unrequested decisions** section: anything chosen that the brief did not specify (API names, defaults, wording, format choices). Empty is fine; omitted is not.
- When the brief offers alternatives, the subagent picks the one that preserves current user-visible behaviour, or asks.
