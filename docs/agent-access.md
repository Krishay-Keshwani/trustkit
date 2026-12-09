# Agent data access (per client)

Each client sets how much of its data the AI agent (`grc` profile, MCP tools, kanban workers) may read:

```
trust client access <slug>                    # show
trust client access <slug> --set status-only  # or pseudonymised (default) | full
```

| Level | Agent may read | Typical client |
|---|---|---|
| `status-only` | `status/`, `reports/`, `policies/`, `program.yaml`, `engagement.md`, `audits/`, `kb/answer-bank.json` | Regulated or very cautious clients; the agent works from readiness results and policies only |
| `pseudonymised` (default) | Everything above, plus email-free datasets (`person_id` instead of emails), SQL exception rows, the evidence manifest (metadata) and the registers (risks, vendors, privacy, incidents, campaigns, AI systems, assets, commitments, kb) | Most clients |
| `full` | Everything above, plus raw evidence files under `evidence/files/` | Clients who explicitly agree that evidence content may be processed by the model provider |

These are **never** readable at any level: `datasets/_identities.jsonl` (the person_id-to-email map), `datasets/.salt`, `portal/` (app database, outbox), `.git/`, and anything outside the client folder.

## How it is enforced
- **Code:** `trustkit.access.agent_may_read(program, relpath)` is the single rule used by agent-facing trustkit interfaces. The MCP server exposes only the tools a level allows: at `status-only` get_status, list_gaps, get_control (no evidence IDs), search_policies and answer_question; from `pseudonymised` also list_evidence (metadata only), list_commitments and request_task (still off unless the operator sets TRUST_MCP_ALLOW_TASKS=1).
- **Task briefs:** `trust task` appends the client's rules to every kanban task body (`agent_rules(program)`).
- **Agent instructions:** the `grc` SOUL tells the agent to check `trust client access <slug>` before opening files and to prefer `trust` commands over reading files.

**Honest limit:** the agent's generic file and terminal tools are not sandboxed per client by trustkit. For those, enforcement rests on the rules in the task brief and the SOUL. If a client needs a hard technical guarantee, use `status-only` and run that client's work from a separate OS account whose file permissions cover only that client's `status/`, `reports/` and `policies/`.

Choose the level per client at onboarding and record the client's agreement in `engagement.md`.
