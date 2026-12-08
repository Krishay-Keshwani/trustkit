# Agent layer (Hermes `grc` profile + repo automation)

The platform computes status and holds evidence; the Hermes `grc` profile is the analyst that reads
that status, drafts, explains and queues work. Nothing in this layer changes client systems, and
nothing writes status or evidence except the `trust` CLI.

Readiness wording applies everywhere: "readiness", "not an audit opinion".

## 1. Hermes profile `grc`

Lives outside the repo, in `%LOCALAPPDATA%/hermes/profiles/grc/` (cloned from `soc2`; `soc2` is untouched).

```
hermes profile create grc --clone-from soc2 --description "Agentyo GRC analyst: ..."
hermes profile list
hermes -p grc chat -q "Reply with only: ok"
```

`SOUL.md` fixes the behaviour: readiness not opinions; auditors are chosen independently by the client;
read-only toward client systems (recommend fixes, never apply); client isolation (one client folder per task,
no client facts in memory); evidence and status only via `trust`; **data minimisation** (work from
`trust status --json`, pseudonymised datasets using `person_id`, and policies; no raw evidence files or
`datasets/_identities.jsonl` without an explicit task requirement and user approval); credentials by name only;
every finding cites requirement + control + evidence IDs; honest statuses.

### Skills (`skills/compliance/`)

| Skill | Use it for |
|---|---|
| `grc-program` | client setup, scope, readiness overview (`references/tsc-criteria.md` holds SOC 2 criteria IDs) |
| `grc-evidence` | adding/verifying evidence, dataset sync/import, sampling |
| `grc-gap` | gap register from `trust status --json`, reports, SoA |
| `grc-policy` | policy drafting, approval, review dates |
| `grc-risk` | risk assessment and register |
| `grc-vendor-review` | vendor due diligence and scoring |
| `grc-framework-ingest` | producing catalog proposal files for a human to review |
| `grc-auditor-pbc` | audits, PBC lists, pseudonymised export |
| `grc-questionnaire` | customer questionnaires from the answer bank |
| `grc-fixit` | remediation guidance for failing checks |
| `grc-integrations` | connectors, CSV import, endpoint ingest, discovery |
| `grc-ai-governance` | AI inventory, ISO 42001, AI Act, NIST AI RMF |
| `grc-privacy` | RoPA, DPIA, DSAR, incidents (GDPR, DPDP, HIPAA) |

Each has front matter (`name`, `description` starting "Use when", `version`, `metadata.hermes.tags`,
`related_skills`) and the sections *When to use*, *Commands*, *Workflow*, *Pitfalls*, *Output template*.

`grc-framework-ingest` never writes to `catalog/`: it produces a proposal folder with the framework YAML, a
mapping fragment (`<framework>--<area>.yaml`) and a rationale file with one line and a confidence per mapping.
A human reviews and moves the files; the catalog rules in `CONTRACTS.md` apply (quoted numeric IDs,
paraphrased titles for licensed standards, `verified: false` until checked).

## 2. Monitor cron

`profiles/grc/scripts/trust-monitor.sh` loops `~/compliance/clients/*/program.yaml`, runs
`trust monitor <slug>` and prints only what `trust` prints.

```
hermes -p grc cron create "0 6 * * *" --name grc-monitor --no-agent --script trust-monitor.sh \
       --deliver local --timezone Asia/Kolkata
hermes -p grc cron list
```

Output is delivered locally (`--deliver local`): monitor lines name controls and statuses, so they must not go to
chat channels such as Telegram.

## 3. Remediation guides and `trust fixit`

`catalog/remediations/<check-id>.md` exists for every CLI check, every SQL check and the planned SQL ids.
Sections: *Why it matters*, *Console steps*, *CLI* (read-only verify command, then the change command labelled
"run this yourself"), *Terraform / IaC*, *Verify* (`trust check run <slug> --only <id>`).
`trust fixit <slug>` prints, for each failing automated spec in the computed status, the guide path and a
one-line summary. It executes nothing; the client applies fixes.

## 4. Automations (`<client>/automations.yaml`)

```yaml
rules:
  - id: mfa-regression
    when: {control: "IAM-*", to: [fail], from: [pass], framework: soc2-2017}   # from and framework optional
    do:
      - create_task: {title: "Fix {control}", body: "{control} went {from} -> {to}. Run trust fixit {slug}."}
      - notify_owner: {}
      - log: {}
```

* Strict schema (`extra=forbid`); one action per `do` item; unique rule ids; statuses are the platform's.
* Placeholders: `{control} {from} {to} {slug} {owner_role} {title}`.
* Hooked into `trust monitor` through `MONITOR_HOOKS`: each rule fires once per matching change line (`CONTROL: old -> new`;
  a first run counts as `new -> status`). A run with no status change fires nothing.
* `create_task` calls `trust task <slug> <title> <body>` as a subprocess; `notify_owner` writes an `.eml` for the
  control's `owner_role` into `<client>/outbox/`; `log` prints a line.
* An invalid file produces an `AUTOMATION-ERROR` line; it never breaks the monitor.
* `trust automation list <slug>`; `trust automation test <slug> --control IAM-01 --to fail [--from pass]` is a dry run.

## 5. Playbooks (`playbooks/*.yaml`)

Templates: `new-soc2-client`, `new-iso27001-client`, `annual-risk-assessment`, `vendor-onboarding`, `incident-tabletop`.
A step is `{id, title, kind: task|approval, body, depends_on: [ids]}`; the graph must be acyclic.

```
trust playbook list
trust playbook run <slug> <playbook> --dry-run   # prints the hermes commands
trust playbook run <slug> <playbook>             # creates the tasks on board grc-<slug>
```

Tasks are created in dependency order with `hermes kanban --board grc-<slug> create ... --parent <id>`, so a step stays in
`todo` until every parent is done. `task` steps are assigned to `grc`; `approval` steps are assigned to a human name
(`krishay`, override with `--approver` or `TRUST_APPROVER`) that no profile resolves to, so no worker claims them; the human
completes the card with `hermes kanban --board grc-<slug> complete <id>`, which releases the next steps. Each step has an
idempotency key (`playbook:<slug>:<playbook>:<step>`), so re-running after a failure does not duplicate tasks. The board
must exist (`trust client init --board`).

## 6. Owner notifications

* `<client>/owners.yaml`: `{owner_role: [emails]}`. Local only: `owners.yaml` and `outbox/` are added to the client's
  `.gitignore`, never copied into evidence. Roles are the controls' `owner_role` values.
* `trust notify digest <slug>` builds one digest per owner role into `<client>/outbox/*.eml`: failing, error, stale and
  no-evidence controls they own, plus unapproved or overdue policies (read from `policies/*.md` front matter).
* `<client>/notify.yaml` holds env var **names** only:

```yaml
host_env: ACME_SMTP_HOST
port: 587
user_env: ACME_SMTP_USER
password_env: ACME_SMTP_PASS
from: grc@example.com
```

* `trust notify send <slug>` is a dry run (counts only). `--send` delivers through `smtplib` (STARTTLS, or SSL on port 465)
  and moves delivered messages to `outbox/sent/`. Messages for roles without addresses are skipped and counted.
* Addresses are never printed or logged; output reports counts. Telegram and other chat channels never carry client data.

## 7. Legacy scripts

`~/compliance/new-client.sh` and `soc2-task.sh` are shims that print
`deprecated: use trust client init --board / trust task` and exit 1.
