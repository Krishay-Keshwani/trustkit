"""trust ai list|propose|validate <slug>."""
from __future__ import annotations

import yaml

from ..aisystems import EVIDENCE_SPEC, PROPOSED_REL, REGISTER_REL, load_register, validate_register
from ..discovery import (KnowledgeBase, ai_proposals, build_proposals, collect_observations, registered_names,
                         write_ai_proposals)
from ..redact import redact
from ._util import commit, ctx, subparsers
from datetime import datetime, timezone


def register(sub) -> None:
    ai = subparsers(sub, "ai", "AI systems register")
    ls = ai.add_parser("list", help="show registered AI systems and pending proposals")
    ls.add_argument("slug")
    ls.set_defaults(func=cmd_list)
    pr = ai.add_parser("propose", help="write ai-systems/proposed.yaml from discovered apps (proposals only)")
    pr.add_argument("slug")
    pr.set_defaults(func=cmd_propose)
    va = ai.add_parser("validate", help="validate register.yaml; flags high-risk without oversight, overdue reviews, prohibited")
    va.add_argument("slug")
    va.add_argument("--evidence", action="store_true", help=f"store the validated register as manual evidence for {EVIDENCE_SPEC}")
    va.set_defaults(func=cmd_validate)


def cmd_list(args) -> int:
    c = ctx(args.slug)
    reg = load_register(c.dir)
    for s in reg.systems:
        appr = s.approved_at.isoformat() if s.approved_at else "unapproved"
        print(f"{s.id:28} {s.risk_tier:10} {s.role:9} {s.vendor:22} personal_data={'yes' if s.personal_data else 'no':3} "
              f"approved={appr} review_due={s.review_due or '-'}")
    print(f"{len(reg.systems)} AI systems registered")
    prop = c.dir / PROPOSED_REL
    if prop.exists():
        n = len((yaml.safe_load(prop.read_text(encoding="utf-8")) or {}).get("proposals") or [])
        print(f"{n} pending proposals in {PROPOSED_REL.as_posix()}")
    return 0


def cmd_propose(args) -> int:
    c = ctx(args.slug)
    kb = KnowledgeBase()
    skip_ai = registered_names(c.dir, REGISTER_REL.as_posix(), ("id",), "systems")
    props = build_proposals(kb, collect_observations(c.dir))
    ai = ai_proposals(kb, props, skip_ai)
    header = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "status": "PROPOSALS ONLY - not added to the register"}
    write_ai_proposals(c.dir, ai, header)
    print(f"{len(ai)} AI system proposals written to {PROPOSED_REL.as_posix()} (register untouched)")
    commit(args, args.slug, f"ai propose: {len(ai)}")
    return 0


def cmd_validate(args) -> int:
    c = ctx(args.slug)
    reg = load_register(c.dir)
    findings = validate_register(reg)
    for f in findings:
        print(f)
    errors = [f for f in findings if f.level == "ERROR"]
    print(f"{len(reg.systems)} systems, {len(errors)} errors, {len(findings) - len(errors)} warnings")
    if args.evidence:
        if errors:
            print("evidence NOT written: fix the errors first")
            return 1
        spec = c.catalog.evidence_spec(EVIDENCE_SPEC)
        data = redact((c.dir / REGISTER_REL).read_text(encoding="utf-8"), c.program.redact_emails).encode("utf-8")
        e = c.store.add_bytes(data, name="ai-systems-register.yaml", meta={
            "source": "manual", "spec": spec.id, "method": "ai validate --evidence (schema + rules passed)",
            "note": f"{len(reg.systems)} systems, {len(findings)} warnings"})
        print(f"{e['id']} {spec.id} sha256={e['sha256'][:12]}")
        commit(args, args.slug, f"evidence: {e['id']} {spec.id}")
    return 1 if errors else 0
