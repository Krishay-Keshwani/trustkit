# People without completed background verification

Some people have no background-verification record, or the result is not 'clear'.

Check id: `sql.people.no_bgv`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC1.4 (commitment to competence, screening) and ISO 27001 A.6.1 (screening). Control HR-02. Applicable law and consent rules vary; confirm with HR/counsel.

## Console steps
1. List the `person_id`s from the check output.
2. HR confirms which have a completed verification (maybe not yet imported) and which are missing.
3. Initiate BGV with the provider after obtaining consent; do not record results in the platform beyond status.
4. Re-import the `bgv` dataset and re-run the check; for exclusions record a reason in program.yaml.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.no_bgv   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself with the BGV provider (initiate verification for the listed people).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.no_bgv
trust status <slug> --json
```
