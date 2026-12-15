---
name: compliance-automation
description: "Use for SOC 2/ISO 27001 GRC tooling and readiness checks."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [compliance, grc, soc2, iso27001, evidence, audit, readiness]
    related_skills: [test-driven-development, requesting-code-review]
---

# Compliance automation (GRC platform work)

## When to Use

Trigger on any request to build, extend, or review SOC 2, ISO 27001, or other audit-readiness tooling: evidence collection, automated checks, control mapping, readiness reports.

Use for building or extending audit-readiness tooling: framework catalogs, evidence stores, read-only cloud/SaaS checks, readiness status and reports. Depth on evidence integrity and status rules is in `references/evidence-and-status.md`.

## Always-on rules

- **Scope is the whole product, not one framework.** When asked for parity with a commercial platform, enumerate every capability that product sells, then build a scorecard: one row per capability, each with a test or check that proves it, and a stated way we do it better. Do not quietly narrow to the first framework.
- **Readiness, never compliance.** Output says "readiness" and "not an audit opinion". Unmapped requirements count as not ready. Nothing in the tool claims a client is certified.
- **Automated checks are read-only.** Only list/get/describe-style commands. Refuse any write verb before execution (delete, put, create, update, attach, detach, apply, remove). Remediation is generated for the client to apply, never executed by the tool.
- **Status is deterministic.** No LLM in the status computation. The latest result per check wins; evidence older than its freshness window is `stale`; a required spec with no evidence is `no-evidence`.
- **Secrets never enter evidence.** Redact tokens and keys from every text upload and every check output before hashing. Credentials are referenced by env var or profile name only, never values in config files.
- **Evidence is immutable and hashed.** Store the SHA-256 per entry in an append-only chain. Verification must detect a single appended byte.
- **Per-client isolation.** One repo per client. No cross-client copying of evidence or config.
- **Publishing.** Push the platform repo only after the parallel streams are merged and the full suite is green on the merged master, so history lands as one clean push. Client repos never get a git remote; each carries a pre-push guard that refuses `git push`. `trust doctor` verifies the guards; `--fix` reinstalls hooks and never removes remotes.
- **Per-client data access.** Each client sets an access level (status-only, pseudonymised, or full) that limits what the AI agent may read. Every agent-facing interface enforces it in code, and each task brief states the level. The identity map and salt are unreadable by the agent at every level. Generic file tools are not sandboxed per client, so say so in the client docs and offer a separate OS account for clients who need a hard guarantee.
- **Finish the build before asking.** When the user asks to complete a plan and defer decisions, build and test every phase first, then return one consolidated list of open decisions. Do not stop mid-build to ask about items the plan already marks as deferred.
- **Monitoring is silent unless something changed.** Scheduled runs print only diffs; an empty run prints nothing.

## Procedure

1. **Scope the frameworks.** Confirm which frameworks and criteria are in scope. Build the catalog as data (YAML): requirements, controls, mappings, and checks. Run a validator that fails on dangling ids and unmapped entries, and report coverage per framework (mapped / total).
2. **Plan as a scorecard.** For parity or feature work, write the plan as a table: capability, how we deliver it, proving test, status. Before marking a row as a gap, grep for the capability: a parity row selects its proof by test name (`k:` selector), so a red row can mean a stale selector rather than a missing feature. After editing `catalog/parity.yaml`, run `trust parity --row N` for each changed row. Ask the user only for decisions that change scope (which systems to connect, hosting, auditor relationships), not for things you can decide from the plan.
3. **Build test-first.** Follow the test-driven-development skill. Red must be an assertion failure, not an import error. Start with catalog validation, then evidence store (hash chain, tamper detection), then redaction, then checks with a fake executor, then status, then reports and CLI. Do not invoke real cloud CLIs in unit tests; inject an executor.
4. **Dogfood on a throwaway client.** Before claiming done, run the real CLI end to end in a scratch client: init, add evidence containing a planted fake secret, verify, corrupt a file and confirm the tamper report, restore it and confirm pass, generate a report, run the monitor twice (second run empty), and confirm git logs one commit per action. Report the actual output.
5. **Commit at green only.** Commit after each green slice with a message naming the capability. When the full suite takes more than 5 minutes (about 4 minutes with `pytest-xdist`, `-n 6`), run it as a background terminal job, not inside execute_code, which has a 5-minute limit. Write to a file, record `ec=$?`, and commit only when `ec` is 0.
6. **Parallel fan-out.** For multi-stream builds, follow `references/parallel-streams.md`.

## Pitfalls

- **Windows native binaries need `C:/` paths.** On a bash-on-Windows shell, MSYS path conversion is off for native programs, so `/c/...` arguments fail with a misleading "cannot find" error. Pass `C:/Users/...` to any native executable such as a Python-installed CLI.
- **Set `* -text` in every client evidence repo.** Git's line-ending conversion rewrites bytes on checkout and silently breaks evidence hashes. Write the `.gitattributes` at init and test for it.
- **Scope git identity to the compliance root.** Use a conditional include in the global gitconfig rather than setting identity globally, so other repos keep their identity.
- **Quote YAML descriptions that contain commas.** Unquoted flow-style text splits into extra fields; a strict schema will catch it, so keep the strict schema.
- **Use a strict pydantic-style schema.** Reject unknown keys. Silent acceptance of misspelled keys hides enabled-but-ignored checks.
- **Pyright LSP noise on Optional values.** Diagnostics like `str | None` passed to dict indexing are real under strict typing; fix them rather than suppressing.
- **Never gate a commit on a piped test run.** `pytest | tail && git commit` commits on red because the pipe returns tail's status. Run pytest unpiped (or check its return code in code) and commit only on exit 0.
- **Make the codebase parallel-safe before fanning out.** Auto-discovered command modules (no shared CLI file), mapping fragments `mappings/<fw>--<area>.yaml` merged at load (base file first), disjoint control-ID number ranges per stream, one git worktree + branch per stream, and a written contracts doc (dataset schemas, evidence meta keys, forbidden core files).
- **Sandbox SQL checks.** Materialise dataset tables, then `SET enable_external_access=false` and `SET lock_configuration=true` before running catalog SQL; verify a `read_csv` of a real file is blocked.
- **Pseudonymise people data by default.** Replace emails with HMAC(client salt) person IDs in datasets; keep the salt and identity map git-ignored and local; re-identify only in the auditor export on explicit request.
- **Author big framework catalogs as `id | title | CONTROLS` tables, then generate YAML.** Write JSON-quoted keys and values, which are valid YAML and keep numeric IDs as strings. Derive mappings by inverting the table, so coverage is checked by construction. On Windows, write with `newline="\n"`.
- **Tests that pin the shipped catalog break when it grows.** Examples are an exact control count, "A.7.1 is unmapped" or "A.8.15 maps only to LOG-01". Make them robust to growth: use `>=`, or strip the mapping inside the test so it keeps checking the same behaviour. Flag these edits so parallel streams don't conflict.
- **Freshness is per spec, not global.** Different evidence types have different windows (for example, access reviews vs. policy acceptance). Store the window in the catalog.
- **Add `tzdata` as a dependency on Windows.** Python there has no IANA timezone database, so `zoneinfo` lookups such as `Asia/Kolkata` or `UTC` fail with a no-data error. Declare `tzdata` at project setup.
- **Re-read any fuzzy-patched block before running tests.** A fuzzy match can silently garble one line while the surrounding text still looks right. Use exact replacements for code, and check the edited lines.
- **Score live agent evals from quiet output.** Call `hermes -p <profile> chat -Q` and strip terminal colour codes before scoring. The default transcript includes tool-call text and styled output, which buries the answer IDs and makes correct answers look missing. Smoke-test one or two questions before a full run, since a full run takes tens of minutes.
- **Assert on structured report output, not prose.** Report tests should parse the table row or section and check its cell, because a substring can match in the wrong section (for example, an at-risk ID mentioned in an explanatory note).
- **Profile SOUL.md is write-protected.** Editing an agent's instructions goes through an approval prompt. If it times out, report the edit as pending. Do not retry it through another tool.
- **Merge stream branches one at a time, testing after each.** Stop at the first conflict or red suite. Count-based test conflicts from parallel streams are resolved toward the robust (`>=`) version.

## References

- `references/parallel-streams.md`: worktree setup, contracts doc, merge loop and conflict policy for parallel build streams.

- `references/evidence-and-status.md`: hash-chain design, status precedence, freshness, and exclusion rules.
