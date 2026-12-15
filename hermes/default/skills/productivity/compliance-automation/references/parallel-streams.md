# Parallel build streams

Use this when several independent workers (subagents) build parts of the same compliance platform at once.

## 1. Make the shared core stable first

Before fanning out, the main branch must already contain:
- The catalog validator, evidence store, redaction, status engine and CLI command loader.
- Auto-discovered command modules, so a worker adds a file instead of editing a shared CLI file.
- A contracts doc listing dataset schemas, evidence metadata keys and the core files workers must not modify.
- A green full suite on main, with the commit recorded.

## 2. Assign ownership

- One git worktree and branch per stream: `git worktree add ../wt/<stream> -b stream/<stream>`.
- Each stream owns a directory or file set. Two streams never edit the same file, except the test files named in the contracts doc.
- Give each stream a disjoint control-ID number range, so IDs never collide.
- Mapping fragments are `mappings/<framework>--<area>.yaml`, merged at load in a fixed order with the base file first.

## 3. Brief each worker

Each brief needs: the stream's files, the contracts doc path, its control-ID range, the test command it must run green, and the rule to commit only at green. Ask for a final report with the branch name and the exact test count.

## 4. Merge loop

For each finished branch, in order:
1. Check that the branch's worktree is clean and committed.
2. Merge into main.
3. Run the full suite, unpiped, and check the exit code.
4. On the first conflict or red suite, stop and resolve it before merging the next branch.

Conflict policy:
- Count-based assertions: keep the robust version (`>=` or behaviour-based), which tolerates catalog growth.
- A test updated by one stream that another stream's merge overwrote: restore it from the owning branch and re-run.
- Integration failures where a test assumed an ID is unmapped: update the assumption to the current mapping, not the code.
- Lock-file conflicts (streams that each added dependencies): keep every added dependency from both sides in `pyproject.toml`, then regenerate the lock with `uv lock`. Never hand-merge conflict markers in the lock file.
- A branch that is green alone can fail after the merge (a shared fixture, a dependency version, or a hook name collision). Run the full suite on the merged result, and read the actual exception in the failing test before changing anything; the test name alone does not say which merge caused it.

## 5. Recovering from failed workers

A worker that fails partway usually leaves committed work in its worktree. Check `git -C` on that worktree (use `C:/` paths on Windows) and its uncommitted diff before re-dispatching. Re-dispatch only the missing parts, and give the new worker the partial state explicitly.
