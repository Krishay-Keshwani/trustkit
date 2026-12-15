# Evidence and status design

## Evidence chain
- Each entry: sequential id, SHA-256 of the stored bytes, collection timestamp, source (manual or check id), spec id, method string, and the hash of the previous entry.
- Verification recomputes every file hash and every chain link. Report each mismatch by entry id.
- Store redacted bytes, then hash. Hashing before redaction makes the stored file and its hash disagree with what a reviewer sees.

## Status precedence (worst wins within a control)
fail > error > stale > no-evidence > pass. `n/a` is ignored when computing the worst, and a control whose every spec is `n/a` is `no-evidence`.

## Requirement mapping
- A requirement is `unmapped` if no control maps to it, `excluded` if every mapped control is excluded with a recorded reason, otherwise the worst status of its active controls.
- Readiness % = passing requirements / applicable requirements, where excluded requirements are removed from the denominator and unmapped ones stay in it.

## Exclusions
- Require a reason string in the client program file. An exclusion without a reason is a validation error.

## Freshness
- Store the freshness window in the catalog per spec. Stale evidence keeps its last result visible; it is not treated as pass.
