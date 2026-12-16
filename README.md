# TrustKit

**A local-first compliance (GRC) engine.** TrustKit maps one set of common controls to many security and privacy
frameworks, collects evidence into a tamper-evident store, and shows each client how ready it is for an audit. A
per-client web portal serves employees, control owners, auditors and vendors.

> TrustKit reports **readiness**. It never says "compliant", and its output is not an audit opinion.

## Why local-first

Compliance data is some of the most sensitive data a company has: who has access to what, which systems fail which
checks, HR records. TrustKit keeps it on the analyst's machine:

- Each client is its own **git repository with no remote**. A pre-push hook blocks any push, and `trust doctor`
  checks every client repo for remotes and missing hooks.
- Evidence goes into a **hash-chained store**: each entry is sealed to the one before it, and `trust evidence verify`
  detects any edit.
- People data is **pseudonymised** before analysis. The identity map and salt stay in the client repo, and AI
  agents can never read them (see [docs/agent-access.md](docs/agent-access.md)).
- The portal binds to `127.0.0.1` and refuses any other address unless explicitly told otherwise.
- Connectors and checks are **read-only**. TrustKit recommends fixes (`trust fixit`) and never applies them.

## What's in the box

| | Count | Notes |
|---|---|---|
| Frameworks | 56 | SOC 2, ISO 27001/27701/42001 and other ISO standards, NIST CSF 2.0 / 800-53 / 800-171, PCI DSS 4.0.1, HIPAA, GDPR, DORA, NIS2, EU AI Act, CMMC, FedRAMP, India (DPDP, CERT-In, RBI, SEBI, IRDAI) and more |
| Mapped to common controls | 28 | Every mapped framework has at least 96.9% of its requirements mapped |
| Common controls | 264 | One control satisfies requirements in many frameworks |
| SQL checks | 45 | Run with DuckDB over normalised datasets (people, accounts, devices, ...) |
| Connector definitions | 26 | Okta, Microsoft Entra / Intune, Google Workspace, GitHub, GitLab, Jira, Slack, Jamf, Kandji, Snyk, BambooHR, Rippling and more. **None verified against a live tenant yet** |
| Tests | 1,037 | `pytest`, including browser tests of the portal with Playwright and axe-core |

Standards bodies own their texts. Licensed standards (ISO, PCI DSS, ...) appear as requirement IDs with short
titles only, and clients need their own copy of the standard.

### Command groups

```
client        programs, frameworks, agent data-access level      status / report   readiness per framework
monitor       sync, check, diff; prints only changes              check / sample    automated checks, audit samples
evidence      hash-chained evidence store                         export            auditor zip: matrix, evidence, manifest
policy        templates, approval, review dates, acknowledgements period            Type II period coverage
access-review campaigns built from the accounts dataset           audit             engagements and PBC request lists
risk / vendor / incident / privacy / ai / assets / commitments    registers
questionnaire / answers / kb                                      fill security questionnaires from approved sources
portal        per-client web portal                               mcp               read-only MCP server for AI agents
soa           ISO 27001 Statement of Applicability                parity            capability scorecard (exits 0 only when all green)
doctor        safety checks on every client repo                  workstation       reproducible setup and encrypted backups
```

Run `trust <group> --help` for details.

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Krishay-Keshwani/trustkit
cd trustkit
uv sync

export TRUST_HOME=~/compliance                 # where client repos live (PowerShell: $env:TRUST_HOME = ...)
uv run trust client init acme --name "Acme Ltd" --frameworks soc2-2017,iso27001-2022
uv run trust policy init acme                   # policy templates into the client repo
uv run trust status acme                        # readiness per framework, control by control
uv run trust report acme --framework soc2-2017  # readiness matrix as a Markdown report
uv run trust evidence verify acme               # check the evidence chain
uv run trust doctor                             # no remotes, push guard in place
```

Then describe the client's systems and integrations in `clients/acme/program.yaml` and run `uv run trust monitor acme`.

### The portal

```bash
uv run trust portal user add acme admin@example.com --role admin
uv run trust portal serve acme                  # http://127.0.0.1:8800
```

Roles: `admin`, `owner` (control owners), `employee`, `auditor` (give each one an expiry date), `vendor`, plus a public trust
centre. Sign-in by email code, TOTP for admins, or OIDC. The pages are server-rendered with no CDN scripts and a
strict content-security policy. Every action that matters for compliance (a policy acknowledgement, an uploaded
piece of evidence, an access-review decision) becomes evidence in the client repo. See
[docs/portal.md](docs/portal.md).

## Documentation

| Topic | Doc |
|---|---|
| Portal (roles, sign-in, security model) | [docs/portal.md](docs/portal.md), [docs/deploy-portal.md](docs/deploy-portal.md) |
| What AI agents may read per client | [docs/agent-access.md](docs/agent-access.md), [docs/agent-layer.md](docs/agent-layer.md) |
| Connectors, SQL checks, endpoint posture | [docs/connectors.md](docs/connectors.md), [docs/sqlchecks.md](docs/sqlchecks.md), [docs/endpoint-and-discovery.md](docs/endpoint-and-discovery.md) |
| Frameworks | [docs/frameworks-security.md](docs/frameworks-security.md), [docs/frameworks-regional.md](docs/frameworks-regional.md) |
| Registers, audits, questionnaires | [docs/registers.md](docs/registers.md), [docs/audit.md](docs/audit.md), [docs/questionnaires-kb-mcp.md](docs/questionnaires-kb-mcp.md) |
| Capability scorecard | [docs/parity.md](docs/parity.md) |
| Rebuilding a workstation and backups | [docs/workstation-setup.md](docs/workstation-setup.md) |

## Development

```bash
uv sync
uv run playwright install chromium              # for the portal browser tests
uv run pytest -q -p no:cacheprovider -n 6
```

## Status

Early (0.1.0) and under active development. The client portal has been redesigned ("Dossier": every page tested in a
browser for accessibility, layout from 320 to 1440 px, light and dark, print, and use without JavaScript). Open work:
verifying connectors against live tenants and data-residency tests.

## Licence

No licence has been granted. The source is public to read, but all rights are reserved.
