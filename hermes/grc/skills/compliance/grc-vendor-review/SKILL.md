---
name: grc-vendor-review
description: "Use when assessing or onboarding a third-party vendor"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, vendor, third-party, due-diligence, dora]
    related_skills: [grc-risk, grc-questionnaire, grc-privacy, grc-ai-governance]
---

# Vendor / Third-Party Review

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A new vendor or sub-processor is onboarded (SOC 2 CC9.2, ISO 27001 A.5.19-5.23, DORA ICT third-party, GDPR Art. 28).
- Vendor reviews are due; discovery found unknown vendors.
- A vendor's SOC report / ISO certificate / DPA needs reviewing.

## Commands
```
trust vendor list <slug>
trust vendor due <slug>                  # reviews overdue or due soon
trust vendor score <slug> <vendor-id>    # deterministic risk tier from vendors/<id>.yaml
trust dataset list <slug>                # vendors_discovered snapshots
trust discover <slug>                    # SaaS / AI discovery summary
trust playbook run <slug> vendor-onboarding --dry-run
trust evidence add <slug> C:/path/vendor-soc2.pdf --spec VND-01.M1
```

## Workflow
1. State client slug and the vendor file `vendors/<vendor-id>.yaml`.
2. Classify: data accessed, criticality, personal data (processor?), AI use, hosting region, subservice role.
3. Request documents: SOC 2 report / ISO certificate (scope + validity), DPA, pen-test summary, subprocessor list, BCP/DR evidence.
4. Review the SOC report: opinion type, period, exceptions, CUECs the client must own, carve-out vs inclusive subservice orgs. If you cannot read the report, say so; do not infer.
5. `trust vendor score`; record tier, residual risk, owner ROLE, next review date.
6. File documents with `trust evidence add`; add vendor risks to the register (`grc-risk`).

## Pitfalls
- Vendor certificates are the vendor's claim; note scope and expiry; they do not make the client ready.
- Never send the client's data to the vendor to "test" it.
- Vendor documents can be confidential; keep them in the client folder only.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Vendor: <id>  Tier: <n>  Data: <types>  Personal data: y/n  AI: y/n
Assurance: <SOC2 Type/period, ISO cert scope/expiry>  Exceptions: <..>
CUECs for client: <list>   Decision: approve / approve with conditions / reject (human)
Next review: <date>  Owner role: <role>
```
