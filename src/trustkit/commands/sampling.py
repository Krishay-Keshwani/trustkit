"""trust sample <slug> --dataset ... --from --to --size N --seed S --spec CHG-01.M1 [--where field=value]."""
from __future__ import annotations

from datetime import date

from ..sampling import DATASETS, draw_sample, parse_where
from ._util import commit, ctx


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"expected YYYY-MM-DD, got {s!r}") from None


def register(sub) -> None:
    p = sub.add_parser("sample", help="deterministic audit sample from a dataset, stored as evidence for a manual spec")
    p.add_argument("slug")
    p.add_argument("--dataset", required=True, choices=list(DATASETS))
    p.add_argument("--from", dest="start", required=True, type=_date, metavar="YYYY-MM-DD")
    p.add_argument("--to", dest="end", required=True, type=_date, metavar="YYYY-MM-DD")
    p.add_argument("--size", required=True, type=int)
    p.add_argument("--seed", required=True)
    p.add_argument("--spec", required=True, help="manual evidence spec the sample supports, e.g. CHG-01.M1")
    p.add_argument("--where", action="append", default=[], metavar="field=value", help="repeatable population filter")
    p.add_argument("--date-field", help="override the date column (defaults: changes=merged_at, people=start_date, "
                                        "incidents=detected_at, findings=opened_at)")
    p.set_defaults(func=cmd_sample)


def cmd_sample(args) -> int:
    c = ctx(args.slug)
    r = draw_sample(c, args.dataset, args.start, args.end, args.size, args.seed, args.spec,
                    parse_where(args.where), args.date_field)
    print(f"population {r['population']}, sample {len(r['sample'])}, seed {args.seed}, "
          f"evidence {r['evidence']['id']} for {args.spec}")
    if r["body"].get("note"):
        print(r["body"]["note"])
    commit(args, args.slug, f"sample: {r['evidence']['id']} {args.spec}")
    return 0
