# Questionnaires, knowledge hub and MCP server

Everything here answers from what the client can actually back up. An answer is only asserted when it comes from a
**passing control** (with its evidence IDs), an **approved policy** (front matter `approved_at` set), or a **published source**
in the knowledge hub (cited with its URL). Everything else is `NEEDS HUMAN`. Readiness wording only: nothing here is an audit opinion or a certification claim.

## Answer bank

```
trust answers build <slug>                              # writes <client>/kb/answer-bank.json
trust answers ask <slug> "Do you review access quarterly?" [--threshold 0.3] [--json]
```

- One entry per in-scope control. Passing controls get the catalog statement plus citations (control ID, evidence IDs). Controls that are not passing (no evidence, stale, failing) get an `IN PROGRESS, not asserted` entry that is never used as an answer.
- One entry per section of each **approved** policy (`policies/*.md`). Drafts are excluded.
- Retrieval is deterministic TF-IDF with a fixed synonym table (`src/trustkit/retrieval.py`): same question, same ranking, no model call, no network.
- A question below the confidence threshold, or whose best match is not asserted, returns `NEEDS HUMAN` with a lead (the closest control) but no invented text.

## Filling a questionnaire

```
trust questionnaire fill <slug> caiq.xlsx --question-col Question --answer-col Answer --out filled.xlsx
trust questionnaire fill <slug> rfp.csv   --question-col B --answer-col C --out filled.csv [--sheet S] [--header-row N] [--threshold 0.3] [--overwrite]
```

- Works on `.xlsx` (openpyxl; other sheets, formatting and other columns are left alone) and `.csv`.
- Adds `Confidence`, `Citations` and `Review` columns next to the answer column. Every asserted answer has a citation; every other row says `NEEDS HUMAN` and is marked for review.
- Existing answers are kept unless `--overwrite`.
- Cell text is neutralised against spreadsheet formula injection (`=`, `+`, `-`, `@` prefixes).
- Prints `N questions: X answered with citations, Y quoted from published sources, Z NEEDS HUMAN`.

## Knowledge hub

```
trust kb add <slug> https://trust.example.com/security [--title "Public security page"]
trust kb add <slug> ./whitepaper.md
trust kb list <slug>
trust kb search <slug> "encryption at rest" [--limit 5]
```

- Public HTTPS pages and local `.md`/`.txt`/`.html` documents are split into snippets and stored under `<client>/kb/` with their source. Each add is registered as evidence (hash-chained).
- Refused before any request: non-HTTPS, URLs with credentials or tokens, localhost/private addresses (including redirects to them). Size and content-type caps apply.
- Secrets and e-mail addresses are redacted before storage.
- A knowledge-hub snippet can add context and a cited quote. It can **never** override a failing or missing control.

## MCP server (local stdio only)

```
trust mcp <slug>        # speaks MCP on stdin/stdout; nothing is opened on the network
```

Tools: `get_status`, `list_gaps`, `get_control`, `list_evidence`, `search_policies`, `answer_question`, `request_task`.
All except `request_task` are read-only. Output is IDs, counts, statuses and cited text; e-mail-like strings are masked in every string.
`request_task` refuses unless the operator starts the server with `TRUST_MCP_ALLOW_TASKS=1`; when enabled it only runs `trust task <slug> ...`
(queues a kanban task for a human-supervised agent).

### Data-access level is per client

The level comes from the client's `agent_access` (`trust client access <slug>`; see `docs/agent-access.md`) and is enforced in code with
`trustkit.access.agent_may_read`:

| Level | Tools offered | Notes |
|---|---|---|
| `status-only` | `get_status`, `list_gaps`, `get_control`, `search_policies`, `answer_question` | No evidence IDs anywhere (`get_control` omits `evidence_ids`; answers cite controls and policies only). `list_evidence` and `request_task` are not offered and refuse if called directly. |
| `pseudonymised` (default) | all of the above plus `list_evidence`, `request_task` (still needs the env opt-in) | Evidence metadata only: IDs, dates, result, hash, spec. |
| `full` | same tool set as `pseudonymised` | Even at `full`, **no tool returns file bytes, identities, the identity map or the salt**. |

A level the server does not recognise reads nothing (fails closed).

## What is tested

`tests/qa/` covers the bank (approved-only policies, non-passing never asserted), a synthetic 20-question CAIQ sheet (xlsx and csv),
snippet citation, SSRF refusals, the MCP tools in-process and over a real stdio process, and each access level (tool lists, evidence-ID
hiding, no identities/salt/bytes in any output).
