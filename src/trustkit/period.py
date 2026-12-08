"""SOC 2 Type II style period coverage over the evidence manifest. Deterministic; no LLM.

Automated specs: for every day in the window, the most recent result *as of that day* (UTC date of
``collected_at``, per zone for CLI checks; SQL checks are zone-agnostic) is looked up. A day counts as
``pass`` only when the latest result of every applicable zone is ``pass``. Days with a non-pass latest result
are ``fail`` days; days before the first result of some zone are ``no-data`` days. A *gap* is a run of
consecutive non-pass days (fail or no-data) longer than ``GAP_DAYS``.

Manual specs: the window is cut into the intervals demanded by the control frequency and each interval must
hold at least one evidence record (matching ``meta.spec``, collected inside the interval):

* quarterly -> every calendar quarter touching the window; monthly -> every calendar month
* weekly -> every ISO week; daily -> every day; continuous -> consecutive blocks of the spec's freshness_days
* annual / event -> one interval covering the whole window (at least one record)

Intervals at the window edges are clipped to the window. This is a readiness view, not an audit opinion.
"""
from __future__ import annotations

import json
from bisect import bisect_right
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from .reports import _cell
from .status import datasets_present, zones_of

GAP_DAYS = 7
SQL_ZONE = "-"


# ----------------------------------------------------------------------------- helpers
def _day(e: dict) -> date:
    t = datetime.fromisoformat(e["collected_at"])
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).date()


def _daterange(start: date, end: date):
    for i in range((end - start).days + 1):
        yield start + timedelta(days=i)


def _clip(a: date, b: date, start: date, end: date) -> tuple[date, date]:
    return max(a, start), min(b, end)


def required_intervals(frequency: str, start: date, end: date, freshness_days: int = 90) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    if frequency == "quarterly":
        y, q = start.year, (start.month - 1) // 3
        while date(y, q * 3 + 1, 1) <= end:
            m_end = q * 3 + 3
            out.append(_clip(date(y, q * 3 + 1, 1), date(y, m_end, monthrange(y, m_end)[1]), start, end))
            q += 1
            if q == 4:
                y, q = y + 1, 0
    elif frequency == "monthly":
        y, m = start.year, start.month
        while date(y, m, 1) <= end:
            out.append(_clip(date(y, m, 1), date(y, m, monthrange(y, m)[1]), start, end))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    elif frequency == "weekly":
        d = start - timedelta(days=start.weekday())
        while d <= end:
            out.append(_clip(d, d + timedelta(days=6), start, end))
            d += timedelta(days=7)
    elif frequency == "daily":
        out = [(d, d) for d in _daterange(start, end)]
    elif frequency == "continuous":
        step = max(1, freshness_days)
        d = start
        while d <= end:
            out.append((d, min(end, d + timedelta(days=step - 1))))
            d += timedelta(days=step)
    else:                                   # annual, event: at least one record in the window
        out = [(start, end)]
    return out


def _states(results: list[tuple[date, int, str]], start: date, end: date) -> list[str]:
    """Per-day state for one (check, zone): 'pass' | 'fail' | 'nodata'. `results` sorted by (date, seq)."""
    days = [r[0] for r in results]
    states = []
    for d in _daterange(start, end):
        i = bisect_right(days, d) - 1
        states.append("nodata" if i < 0 else "pass" if results[i][2] == "pass" else "fail")
    return states


def _combine(per_zone: dict[str, list[str]], n: int) -> list[str]:
    out = []
    for i in range(n):
        s = {z[i] for z in per_zone.values()}
        out.append("fail" if "fail" in s else "nodata" if "nodata" in s else "pass")
    return out


def _gaps(states: list[str], start: date, min_days: int) -> list[dict]:
    gaps, i, n = [], 0, len(states)
    while i < n:
        if states[i] == "pass":
            i += 1
            continue
        j = i
        while j + 1 < n and states[j + 1] != "pass":
            j += 1
        length = j - i + 1
        if length > min_days:
            run = states[i:j + 1]
            gaps.append({"from": (start + timedelta(days=i)).isoformat(), "to": (start + timedelta(days=j)).isoformat(),
                         "days": length, "fail_days": run.count("fail"), "no_data_days": run.count("nodata")})
        i = j + 1
    return gaps


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


# ----------------------------------------------------------------------------- coverage
def period_coverage(catalog, program, entries: list[dict], start: date, end: date, framework: str | None = None,
                    now: datetime | None = None, chain_head: str = "") -> dict:
    if end < start:
        raise ValueError("--to must not be before --from")
    if framework is not None and framework not in program.frameworks:
        raise ValueError(f"{framework} is not in scope for {program.slug}")
    fws = [framework] if framework else list(program.frameworks)
    now = now or datetime.now(timezone.utc)
    excluded = {x.control for x in program.exclusions}
    present = datasets_present(entries)
    total_days = (end - start).days + 1
    by_check: dict[tuple[str, str], list[tuple[date, int, str]]] = {}
    by_spec: dict[str, list[dict]] = {}
    for e in entries:
        if e.get("check"):
            by_check.setdefault((e["check"], e.get("zone", "main") if e["check"] not in catalog.sqlchecks else SQL_ZONE),
                                []).append((_day(e), e["seq"], str(e.get("result", "error"))))
        if e.get("spec"):
            by_spec.setdefault(e["spec"], []).append(e)
    for v in by_check.values():
        v.sort()

    automated, manual = [], []
    for ctl in sorted(catalog.controls_for(fws), key=lambda c: c.id):
        if ctl.id in excluded:
            continue
        for spec in ctl.evidence:
            if spec.kind == "automated":
                cid = spec.check or ""
                if cid in catalog.sqlchecks:
                    zones = [SQL_ZONE] if catalog.check_applicable(cid, present) else []
                else:
                    zones = [zid for zid, systems in zones_of(program)
                             if catalog.check_applicable(cid, {k for k, v in systems.model_dump().items() if v})]
                row = {"spec": spec.id, "control": ctl.id, "check": cid, "zones": zones}
                if not zones:
                    automated.append({**row, "status": "n/a", "days": total_days, "pass_days": 0, "pct": 0.0,
                                      "zone_pct": {}, "gaps": []})
                    continue
                per_zone = {z: _states(by_check.get((cid, z), []), start, end) for z in zones}
                combined = _combine(per_zone, total_days)
                automated.append({**row, "status": "measured", "days": total_days, "pass_days": combined.count("pass"),
                                  "pct": _pct(combined.count("pass"), total_days),
                                  "zone_pct": {z: _pct(s.count("pass"), total_days) for z, s in per_zone.items()},
                                  "gaps": _gaps(combined, start, GAP_DAYS)})
            else:
                evs = by_spec.get(spec.id, [])
                ivs = []
                for a, b in required_intervals(ctl.frequency, start, end, spec.freshness_days):
                    ids = [e["id"] for e in evs if a <= _day(e) <= b]
                    ivs.append({"from": a.isoformat(), "to": b.isoformat(), "met": bool(ids), "evidence": ids})
                met = sum(i["met"] for i in ivs)
                manual.append({"spec": spec.id, "control": ctl.id, "frequency": ctl.frequency, "intervals": ivs,
                               "met": met, "required": len(ivs),
                               "missing": [f"{i['from']}..{i['to']}" for i in ivs if not i["met"]]})
    measured = [a for a in automated if a["status"] == "measured"]
    return {"client": program.slug, "framework": framework or "all", "from": start.isoformat(), "to": end.isoformat(),
            "days": total_days, "gap_threshold_days": GAP_DAYS, "generated_at": now.isoformat(timespec="seconds"),
            "chain_head": chain_head,
            "summary": {"automated_specs": len(measured),
                        "automated_avg_pct": round(sum(a["pct"] for a in measured) / len(measured), 1) if measured else 0.0,
                        "automated_with_gaps": sum(bool(a["gaps"]) for a in measured),
                        "manual_specs": len(manual),
                        "manual_complete": sum(m["met"] == m["required"] for m in manual)},
            "automated": automated, "manual": manual}


def period_md(rep: dict, program_name: str) -> str:
    s = rep["summary"]
    out = [f"# Period coverage {rep['from']} to {rep['to']}: {program_name} ({rep['framework']})", "",
           f"- Generated: {rep['generated_at']}",
           f"- Evidence chain head: `{rep['chain_head']}`",
           f"- Window: {rep['days']} days; gaps listed when a run of non-pass or no-data days exceeds {rep['gap_threshold_days']} days",
           f"- Automated specs measured: {s['automated_specs']} (average coverage {s['automated_avg_pct']}%, "
           f"{s['automated_with_gaps']} with gaps)",
           f"- Manual specs with every required interval evidenced: {s['manual_complete']}/{s['manual_specs']}",
           "- A day passes when the most recent result as of that day (per zone) was pass. "
           "This is a readiness assessment, not an audit opinion.", "",
           "## Automated evidence", "", "| Spec | Check | Zones | Days passing | Coverage | Gaps > 7 days |", "|---|---|---|---|---|---|"]
    for a in rep["automated"]:
        if a["status"] == "n/a":
            out.append(f"| {a['spec']} | {_cell(a['check'])} | - | - | n/a | not applicable (no system/dataset) |")
            continue
        gaps = "; ".join(f"{g['from']}..{g['to']} ({g['days']}d)" for g in a["gaps"]) or "none"
        out.append(f"| {a['spec']} | {_cell(a['check'])} | {', '.join(a['zones'])} | {a['pass_days']}/{a['days']} "
                   f"| {a['pct']}% | {gaps} |")
    out += ["", "## Manual evidence", "", "| Spec | Frequency | Intervals evidenced | Missing intervals |", "|---|---|---|---|"]
    for m in rep["manual"]:
        out.append(f"| {m['spec']} | {m['frequency']} | {m['met']}/{m['required']} | "
                   f"{', '.join(m['missing']) if m['missing'] else 'none'} |")
    return "\n".join(out) + "\n"


def period_json(rep: dict) -> str:
    return json.dumps(rep, indent=2, sort_keys=True) + "\n"
