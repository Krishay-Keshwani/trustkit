"""Cross-system checks: SQL over the latest dataset snapshots, with external access disabled."""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from .datasets import latest_snapshots
from .evidence import EvidenceStore
from .models import DATASET_SCHEMA, Program, SqlCheck
from .redact import redact


def _add_missing_columns(con, ds: str) -> None:
    """Give every dataset table its full contract: absent optional columns become typed NULLs."""
    present = {row[0] for row in con.execute(f'DESCRIBE "{ds}"').fetchall()}
    for col, typ in DATASET_SCHEMA.get(ds, {}).items():   # names/types are trusted constants
        if col not in present:
            con.execute(f'ALTER TABLE "{ds}" ADD COLUMN "{col}" {typ}')


def _params(program: Program | None, now: datetime) -> list[tuple[str, str]]:
    rows = [("now", now.isoformat(timespec="seconds"))]
    if program is not None:
        rows += [(f"sla_{k}", str(v)) for k, v in program.sla.items()]
        rows += [("regulators", ",".join(program.regulators))]
        rows += [(f"regulator_{r}", "1") for r in program.regulators]
    return rows


def run_sql_check(check: SqlCheck, client_dir: Path, store: EvidenceStore, program: Program | None = None,
                  now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    con = duckdb.connect(":memory:")
    con.execute("SET TimeZone = 'UTC'")      # deterministic, machine-independent timestamp handling
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for ds in check.requires:
                files = latest_snapshots(client_dir, ds)
                if not files:
                    raise ValueError(f"{check.id}: dataset '{ds}' has no snapshot "
                                     "(configure an integration and run 'trust dataset sync', or 'trust dataset import')")
                merged = Path(tmp) / f"{ds}.jsonl"
                merged.write_text("".join(f.read_text(encoding="utf-8") for f in files), encoding="utf-8")
                con.execute(f'CREATE TABLE "{ds}" AS SELECT * FROM read_json(?, format = \'newline_delimited\', '
                            "union_by_name = true)", [merged.as_posix()])
                _add_missing_columns(con, ds)
            con.execute("CREATE TABLE params (key VARCHAR, value VARCHAR)")
            con.executemany("INSERT INTO params VALUES (?, ?)", _params(program, now))
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        cur = con.execute(check.query)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()
    result = "pass" if (not rows) == (check.expect == "no_rows") else "fail"
    body = json.dumps({"check": check.id, "title": check.title, "query": check.query, "requires": check.requires,
                       "exception_count": len(rows), "exceptions": rows[:5000]}, indent=2, default=str)
    body = redact(body, mask_emails=bool(program and program.redact_emails))
    return store.add_bytes(body.encode("utf-8"), name=f"{check.id}.json", now=now,
                           meta={"source": "sql", "check": check.id, "result": result, "records": len(rows),
                                 "method": f"duckdb query over {', '.join(check.requires)}"})
