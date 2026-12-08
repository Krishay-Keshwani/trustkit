"""`trust fixit <slug>`: point at remediation guides for failing automated specs. Never executes anything."""
from __future__ import annotations

from pathlib import Path

from ..status import compute
from ._util import Ctx, ctx


def register(sub) -> None:
    p = sub.add_parser("fixit", help="remediation guides for failing automated checks (prints only)")
    p.add_argument("slug")
    p.set_defaults(func=cmd_fixit)


def compute_status(c: Ctx) -> dict:
    return compute(c.catalog, c.program, c.store.entries())


def summary(path: Path) -> str:
    """First prose paragraph after the H1 title of a remediation guide."""
    para: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            if para:
                break
            continue
        if line.strip():
            para.append(line.strip())
        elif para:
            break
    return " ".join(para)


def failing_specs(c: Ctx, st: dict) -> list[tuple[str, str, str, str | None]]:
    """(control id, spec id, check id, evidence id) for each failing automated spec."""
    out = []
    for cid, ctl in sorted(st.get("controls", {}).items()):
        for sid, spec in sorted(ctl.get("specs", {}).items()):
            if spec.get("status") != "fail":
                continue
            es = c.catalog.evidence_spec(sid)
            if es.kind == "automated" and es.check:
                out.append((cid, sid, es.check, spec.get("evidence")))
    return out


def cmd_fixit(args) -> int:
    c = ctx(args.slug)
    rows = failing_specs(c, compute_status(c))
    if not rows:
        print(f"[{args.slug}] no failing automated checks")
        return 0
    for cid, sid, check, ev in rows:
        guide = c.catalog.root / "remediations" / f"{check}.md"
        print(f"FAIL {sid}  control {cid}  check {check}  evidence {ev or '-'}")
        if guide.is_file():
            print(f"  guide:   {guide.as_posix()}")
            print(f"  summary: {summary(guide)}")
        else:
            print(f"  guide:   (none yet for {check})")
        print(f"  verify after the client applies the fix: trust check run {args.slug} --only {check}")
    print(f"{len(rows)} failing automated spec(s). Nothing was executed; the client applies fixes.")
    return 0
