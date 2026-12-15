---
name: work-log-maintenance
description: Use when updating a living work log or portfolio file.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [work-log, portfolio, resume, changelog, sync]
    category: productivity
---

# Work Log Maintenance

A work log is a single master file with a changelog, workstream sections, and sections wrapped in SHAREABLE markers that feed a résumé and portfolio. Update it the same session the work ships.

## When to Use

Use after any finished, shipped or materially changed piece of work, when the user asks to update the log, portfolio or résumé, or when a log's synced copies must be regenerated.

## Always-on rules

- **Edit only the master.** Never edit the synced copies; the sync overwrites them.
- **Every finished piece of work gets** a workstream section (what was built, what changed and why it is better), a dated Changelog entry, and a timeline row when it is a milestone. Update the snapshot table and the "Last updated" header when a new workstream appears.
- **Measured numbers only.** Re-run the measurement for each figure (test runs, counts from git or the repo, job logs). Do not copy numbers from an earlier summary. Label anything projected as *projected*.
- **Speedups use before → after, the ×-factor and the % of time saved**, with a "how measured" column. "3× faster" means a 67% cut in time.
- **Describe the actual state.** While a decision is open, the entry says "awaiting approval" or "in progress", never "done". A reader of the shareable extract cannot see the open question.
- **Shareable sections** (the metrics, skills, résumé and LinkedIn blocks) contain no client names, internal repository or service names, local paths, secrets, vulnerability details, or internal weaknesses. Put that detail in the internal sections only.
- **Résumé and LinkedIn entries change only when the story changes.** Each new entry states the outcome in numbers and is generic enough to publish.

## Procedure

1. Read the header, the table of contents and the last few Changelog entries so the new entries match the existing format. Read only those ranges.
2. Check the file's line endings before editing (`grep -c $'\r'` on the master). A Windows file in CRLF must keep CRLF. Script edits must read and write with newline handling that preserves it, or the whole file becomes one diff.
3. Make the edits with a script or the patch tool, one batch, so the file is never left half-updated.
4. Run the sync explicitly. The backup script reads a hook-style JSON payload on stdin whose `tool_input.file_path` is the master path, then writes both synced copies:
   `python <hooks dir>/worklog_backup.py < <hooks dir>/worklog_payload.json`
   The script exits silently when the path or config does not match, so a clean exit is not proof of success.
5. Verify: `cmp` the master against the full synced copy; check that the shareable extract's generated-at line shows today's date; then scan the extract for internal identifiers before reporting done, e.g. `grep -ciE '<client slugs>|<host or service names>|C:/Users|127\.0\.0\.1|<private repo owner>' <extract>`. Read the count: `grep -c` exits 1 when the count is 0, so do not gate on the exit code.

## Pitfalls

- **The automatic sync runs only on the tool that the hook watches.** Edits made by any other agent or script trigger nothing, so always run step 4. Why: the hook is keyed to a tool event, not to the file.
- **A silent exit means no write happened.** Confirm with `cmp` in step 5 rather than trusting the exit code.
- **Confidential detail leaks through summaries.** Scan the extract after every regeneration; the shareable markers are only as safe as the text inside them.
- **Gating on grep's exit code.** A zero-match scan exits 1 and looks like a failure, and a failed scan exits 1 too. Compare the printed count with the expected count (0 for the extract) instead.
- **Duplicated standing rules.** The rule to keep the log current belongs in memory once; the procedure belongs here. Do not restate the procedure in memory.
