# Applications with unknown vendor

Discovered applications have no identified vendor.

Check id: `sql.apps.unknown_vendor`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
Vendor management (SOC 2 CC9.2, ISO 27001 A.5.19-A.5.22): you cannot assess a supplier you have not identified.

## Console steps
1. Identify the vendor for each listed app (domain, OAuth publisher, invoice).
2. Add it to vendors/register.yaml with tier and data types, or remove the app.
3. Re-run `trust discover` to refresh proposals.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.apps.unknown_vendor   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Remove unwanted apps / OAuth grants in the IdP or Google/Microsoft admin console.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.apps.unknown_vendor
trust status <slug> --json
```
