"""trust period <slug> --from --to [--framework]: Type II period coverage report (markdown + JSON)."""
from __future__ import annotations

from datetime import date, datetime, timezone

from ..period import period_coverage, period_json, period_md
from ._util import commit, ctx


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"expected YYYY-MM-DD, got {s!r}") from None


def register(sub) -> None:
    p = sub.add_parser("period", help="Type II period coverage of automated and manual evidence (md + json)")
    p.add_argument("slug")
    p.add_argument("--from", dest="start", required=True, type=_date, metavar="YYYY-MM-DD")
    p.add_argument("--to", dest="end", required=True, type=_date, metavar="YYYY-MM-DD")
    p.add_argument("--framework")
    p.set_defaults(func=cmd_period)


def cmd_period(args) -> int:
    c = ctx(args.slug)
    now = datetime.now(timezone.utc)
    rep = period_coverage(c.catalog, c.program, c.store.entries(), args.start, args.end, args.framework,
                          now=now, chain_head=c.store.head())
    base = c.dir / "reports" / f"period-{rep['framework']}-{args.start:%Y%m%d}-{args.end:%Y%m%d}"
    base.parent.mkdir(exist_ok=True)
    base.with_suffix(".md").write_text(period_md(rep, c.program.name), encoding="utf-8", newline="\n")
    base.with_suffix(".json").write_text(period_json(rep), encoding="utf-8", newline="\n")
    s = rep["summary"]
    print(base.with_suffix(".md"))
    print(base.with_suffix(".json"))
    print(f"automated: {s['automated_specs']} specs, avg coverage {s['automated_avg_pct']}%, "
          f"{s['automated_with_gaps']} with gaps; manual: {s['manual_complete']}/{s['manual_specs']} fully evidenced")
    commit(args, args.slug, f"period report {args.start}..{args.end}")
    return 0
