"""Deterministic audit sampling over normalised datasets (Type II testing support).

Method (recorded verbatim in the evidence): the population is every row of the latest snapshot of each source
of the dataset whose date field falls inside [from, to] (UTC date) and matches every ``field=value`` filter
(case-insensitive string equality). The population is sorted by its canonical JSON (sorted keys), then
``random.Random(seed).sample(range(N), k)`` picks the positions, which are reported in population order. The
same snapshots, window, filters, seed and size always give the same sample; the SHA-256 of the sorted
population is stored so a reviewer can confirm they drew from the same population.
"""
from __future__ import annotations

import hashlib
import json
import platform
import random
from datetime import date, datetime, timezone

from .datasets import latest_snapshots, read_snapshot
from .redact import redact

DATASETS = ("changes", "people", "incidents", "findings")
DATE_FIELD = {"changes": "merged_at", "people": "start_date", "incidents": "detected_at", "findings": "opened_at"}
METHOD = ("population = rows of the latest snapshot of every source of the dataset with date_field in [from, to] "
          "(UTC dates, inclusive) matching all filters; sorted by canonical JSON (sort_keys); sample = "
          "random.Random(seed).sample(range(N), k) positions, returned in population order")


def parse_day(v) -> date | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    if t.tzinfo is not None:
        t = t.astimezone(timezone.utc)
    return t.date()


def parse_where(items: list[str]) -> list[tuple[str, str]]:
    out = []
    for w in items:
        field, sep, value = w.partition("=")
        if not sep or not field.strip():
            raise ValueError(f"--where expects field=value, got {w!r}")
        out.append((field.strip(), value.strip()))
    return out


def _seed(s: str | int):
    s = str(s)
    return int(s) if s.lstrip("-").isdigit() else s


def _canon(row: dict) -> str:
    return json.dumps(row, sort_keys=True, default=str, ensure_ascii=False)


def population(c, dataset: str, start: date, end: date, where: list[tuple[str, str]],
               date_field: str | None = None) -> tuple[list[dict], dict]:
    """Returns (sorted population rows, info with sources and excluded count)."""
    if dataset not in DATASETS:
        raise ValueError(f"dataset must be one of {', '.join(DATASETS)}")
    field = date_field or DATE_FIELD[dataset]
    files = latest_snapshots(c.dir, dataset)
    if not files:
        raise ValueError(f"no snapshot of dataset '{dataset}' (run 'trust dataset sync/import' or 'trust incident export')")
    snaps = {e.get("snapshot"): e["id"] for e in c.store.entries() if e.get("dataset") == dataset}
    rows, no_date = [], 0
    for f in files:
        for r in read_snapshot(f):
            d = parse_day(r.get(field))
            if d is None:
                no_date += 1
                continue
            if not start <= d <= end:
                continue
            if all(str(r.get(k)).lower() == v.lower() for k, v in where):
                rows.append(r)
    rows.sort(key=_canon)
    rel = [f.relative_to(c.dir).as_posix() for f in files]
    return rows, {"date_field": field, "excluded_no_date": no_date,
                  "source_snapshots": [{"path": p, "evidence": snaps.get(p)} for p in rel]}


def draw_sample(c, dataset: str, start: date, end: date, size: int, seed: str | int, spec: str,
                where: list[tuple[str, str]] | None = None, date_field: str | None = None,
                now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if size < 1:
        raise ValueError("--size must be at least 1")
    if end < start:
        raise ValueError("--to must not be before --from")
    s = c.catalog.evidence_spec(spec)
    if s.kind != "manual":
        raise ValueError(f"{spec} is automated; samples are evidence for manual specs (for example CHG-01.M1)")
    where = where or []
    pop, info = population(c, dataset, start, end, where, date_field)
    n = len(pop)
    k = min(size, n)
    idx = sorted(random.Random(_seed(seed)).sample(range(n), k)) if k else []
    sample = [{"population_index": i + 1, **pop[i]} for i in idx]
    pop_hash = hashlib.sha256("\n".join(_canon(r) for r in pop).encode("utf-8")).hexdigest()
    body = {"spec": spec, "dataset": dataset, "window": {"from": start.isoformat(), "to": end.isoformat()},
            "date_field": info["date_field"], "filters": [{"field": f, "value": v} for f, v in where],
            "population_count": n, "excluded_no_date": info["excluded_no_date"], "requested_size": size,
            "sample_size": k, "seed": str(seed), "method": METHOD, "python": platform.python_version(),
            "population_sha256": pop_hash, "source_snapshots": info["source_snapshots"], "sample": sample}
    if k < size:
        body["note"] = f"population ({n}) is not larger than the requested sample size ({size}); all items selected"
    text = redact(json.dumps(body, indent=2, default=str, ensure_ascii=False), mask_emails=c.program.redact_emails)
    ev = c.store.add_bytes(text.encode("utf-8"), name=f"sample-{dataset}-{start:%Y%m%d}-{end:%Y%m%d}.json", now=now,
                           meta={"source": "sample", "spec": spec, "sample": True, "sample_dataset": dataset,
                                 "population": n, "records": k, "seed": str(seed),
                                 "method": f"deterministic sample of {k} from {n} ({dataset}, seed {seed})"})
    return {"evidence": ev, "population": n, "sample": sample, "body": body}
