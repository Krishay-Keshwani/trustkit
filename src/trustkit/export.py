"""Auditor export: a self-contained zip with the framework matrix, the latest evidence behind it, the hash chain
and instructions to verify it.

Privacy: by default no email address appears anywhere in the zip (datasets already carry pseudonymous
person_id values; any email found in a text file is masked and the file is listed in redactions.txt).
``reidentify=True`` (local use only) additionally adds people-mapping.csv, person_id -> email, limited to the
person_ids that occur in the exported files. This is a readiness export, not an audit opinion.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .audits import load_audit, pbc_csv, pbc_md
from .datasets import identities
from .redact import redact
from .reports import framework_matrix_md
from .status import compute

TEXT_SUFFIXES = {".json", ".jsonl", ".txt", ".csv", ".md", ".yaml", ".yml", ".log"}
SNAPSHOT_TEXT = "text"
VERIFY_SNIPPET = '''\
import hashlib, json
def canon(d): return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
prev = "0" * 64
for line in open("manifest.jsonl", encoding="utf-8"):
    e = json.loads(line)
    body = {k: v for k, v in e.items() if k != "entry_hash"}
    assert e["prev_hash"] == prev, e["id"] + ": chain broken"
    assert hashlib.sha256(canon(body).encode("utf-8")).hexdigest() == e["entry_hash"], e["id"] + ": entry modified"
    prev = e["entry_hash"]
print("chain ok, head", prev)
'''


# ----------------------------------------------------------------------------- selection
def select_evidence(c, status: dict, framework: str, extra_ids: list[str] | None = None) -> dict[str, dict]:
    """Latest evidence per in-scope spec (per zone for CLI checks), the snapshots SQL checks depend on, and
    any explicitly requested ids. Returns {evidence id: manifest entry}."""
    entries = c.store.entries()
    cids = {cid for r in status["frameworks"][framework]["requirements"].values() for cid in r["controls"]
            if status["controls"][cid]["status"] != "excluded"}
    chosen: dict[str, dict] = {}

    def latest(pred):
        cands = [e for e in entries if pred(e)]
        return max(cands, key=lambda e: e["seq"]) if cands else None

    def take(e):
        if e:
            chosen[e["id"]] = e

    for cid in sorted(cids):
        for spec in c.catalog.controls[cid].evidence:
            if spec.kind == "manual":
                take(latest(lambda e, s=spec: e.get("spec") == s.id))
                continue
            check = spec.check or ""
            if check in c.catalog.sqlchecks:
                take(latest(lambda e, k=check: e.get("check") == k))
                for ds in c.catalog.sqlchecks[check].requires:
                    for src in sorted({e.get("source") for e in entries if e.get("dataset") == ds}):
                        take(latest(lambda e, d=ds, s=src: e.get("dataset") == d and e.get("source") == s))
            else:
                for z in sorted({e.get("zone", "main") for e in entries if e.get("check") == check}):
                    take(latest(lambda e, k=check, zz=z: e.get("check") == k and e.get("zone", "main") == zz))
    for eid in extra_ids or []:
        take(next((e for e in entries if e["id"] == eid), None))
    return dict(sorted(chosen.items()))


def _matrix_csv(status: dict, framework: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["requirement", "title", "controls", "status"])
    for rid, r in status["frameworks"][framework]["requirements"].items():
        w.writerow([rid, r["title"], " ".join(r["controls"]), r["status"]])
    return buf.getvalue()


def _readme(c, framework: str, status: dict, head: str, generated_at: str, chosen: dict[str, dict],
            problems: list[str], redacted: list[str], reidentify: bool, audit) -> str:
    f = status["frameworks"][framework]
    out = [f"# Auditor evidence export: {c.program.name}", "",
           f"- Client: {c.program.name} (`{c.slug}`)",
           f"- Framework: {c.catalog.frameworks[framework].name} (`{framework}`)",
           f"- Generated at: {generated_at}",
           f"- Evidence chain head: `{head}`",
           f"- Readiness: {f['readiness']}% of applicable requirements",
           f"- Chain verification at export time: {'OK' if not problems else str(len(problems)) + ' problem(s), see verify.txt'}",
           "- **This is a readiness assessment, not an audit opinion.**"]
    if audit:
        out.append(f"- Audit: `{audit.id}` ({audit.type}, {audit.firm}, status {audit.status}); PBC list in pbc/")
    out += [f"- People identities: "
            + ("**included** in people-mapping.csv (generated with --reidentify; confidential, do not forward)"
               if reidentify else "not included; people appear as pseudonymous person_id values"), "",
            "## Contents", "",
            f"- `matrix-{framework}.md` / `.csv`: requirement-by-requirement status and the controls behind it",
            "- `evidence/files/...`: the latest evidence file for every in-scope control specification "
            "(per zone for automated checks) plus the dataset snapshots those checks depend on",
            "- `evidence-index.csv`: evidence id, spec/check, collected_at, sha256 and path for each included file",
            "- `manifest.jsonl`: the complete hash-chained evidence manifest (all entries, not only included files)",
            "- `verify.txt`: result of the platform's integrity check run at export time"]
    if redacted:
        out.append("- `redactions.txt`: files where email addresses were masked; their bytes differ from the "
                   "manifest hash by design")
    out += ["", "## How to verify", "",
            "1. **Chain**: each line of `manifest.jsonl` carries `entry_hash` = SHA-256 of the entry without "
            "`entry_hash`, serialised as JSON with sorted keys, separators `,` `:` and `ensure_ascii=False`; "
            "`prev_hash` must equal the previous entry's `entry_hash` (first entry: 64 zeros). The last "
            "`entry_hash` must equal the chain head above. Run in this folder:", "", "```python", VERIFY_SNIPPET.rstrip(),
            "```", "",
            "2. **Files**: the SHA-256 of each file under `evidence/` must equal the `sha256` recorded for that "
            "path in `manifest.jsonl` (see `evidence-index.csv`), e.g. `sha256sum evidence/files/<name>`.", "",
            "## Included evidence", "", "| Evidence | Spec / check | Collected | SHA-256 | Path |", "|---|---|---|---|---|"]
    for e in chosen.values():
        out.append(f"| {e['id']} | {e.get('spec') or e.get('check') or e.get('dataset', '')} | {e['collected_at']} "
                   f"| `{e['sha256'][:16]}...` | evidence/{e['path']} |")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- build
def build_export(c, framework: str, audit_id: str | None = None, reidentify: bool = False,
                 now: datetime | None = None) -> dict:
    if framework not in c.program.frameworks:
        raise ValueError(f"{framework} is not in scope for {c.slug}")
    audit = load_audit(c, audit_id) if audit_id else None
    if audit and audit.framework != framework:
        raise ValueError(f"audit {audit.id} is for {audit.framework}, not {framework}")
    now = now or datetime.now(timezone.utc)
    entries = c.store.entries()
    head = c.store.head()
    st = compute(c.catalog, c.program, entries, now=now)
    extra = [i for r in audit.requests for i in r.evidence_ids] if audit else []
    chosen = select_evidence(c, st, framework, extra)
    problems = c.store.verify()
    redacted: list[str] = []
    files: dict[str, bytes] = {}
    for e in chosen.values():
        raw = (c.store.root / e["path"]).read_bytes()
        if not reidentify and Path(e["path"]).suffix.lower() in TEXT_SUFFIXES:
            text = raw.decode("utf-8", errors="replace")
            masked = redact(text, mask_emails=True)
            if masked != text:
                raw = masked.encode("utf-8")
                redacted.append(f"{e['id']} evidence/{e['path']} (original sha256 {e['sha256']})")
        files[f"evidence/{e['path']}"] = raw

    def clean(text: str) -> str:
        return text if reidentify else redact(text, mask_emails=True)

    manifest = c.store.manifest.read_text(encoding="utf-8") if c.store.manifest.exists() else ""
    clean_manifest = clean(manifest)
    if clean_manifest != manifest:
        redacted.append("manifest.jsonl (email-like text in entry metadata masked; chain hashes will not recompute)")
    matrix = framework_matrix_md(c.catalog, c.program, st, framework, head)
    index = io.StringIO()
    w = csv.writer(index, lineterminator="\n")
    w.writerow(["evidence_id", "spec_or_check", "zone", "collected_at", "sha256", "path"])
    for e in chosen.values():
        w.writerow([e["id"], e.get("spec") or e.get("check") or e.get("dataset", ""), e.get("zone", ""),
                    e["collected_at"], e["sha256"], f"evidence/{e['path']}"])
    parts: dict[str, str] = {
        "README.md": _readme(c, framework, st, head, st["generated_at"], chosen, problems, redacted, reidentify, audit),
        f"matrix-{framework}.md": matrix,
        f"matrix-{framework}.csv": _matrix_csv(st, framework),
        "evidence-index.csv": index.getvalue(),
        "manifest.jsonl": clean_manifest,
        "verify.txt": (f"{len(entries)} entries checked, {len(problems)} problems; chain head {head}\n"
                       + "".join(f"INTEGRITY {p}\n" for p in problems)),
    }
    if redacted:
        parts["redactions.txt"] = "\n".join(redacted) + "\n"
    if audit:
        today = now.date()
        parts[f"pbc/{audit.id}-pbc.md"] = pbc_md(c, audit, today)
        parts[f"pbc/{audit.id}-pbc.csv"] = pbc_csv(audit, today)
    contents = {k: clean(v).encode("utf-8") for k, v in parts.items()}
    if reidentify:
        ids = identities(c.dir)
        blob = b"\n".join(files.values()).decode("utf-8", errors="ignore")
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["person_id", "email"])
        for pid in sorted(ids):
            if pid in blob:
                w.writerow([pid, ids[pid]])
        contents["people-mapping.csv"] = buf.getvalue().encode("utf-8")
    contents.update(files)

    out = c.dir / "reports" / f"export-{framework}-{now:%Y%m%d-%H%M%S}.zip"
    out.parent.mkdir(exist_ok=True)
    stamp = (max(now.year, 1980), now.month, now.day, now.hour, now.minute, now.second - now.second % 2)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(contents):
            zi = zipfile.ZipInfo(name, date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, contents[name])
    return {"path": out, "evidence": sorted(chosen), "redacted": redacted, "problems": problems, "head": head,
            "reidentified": reidentify}
