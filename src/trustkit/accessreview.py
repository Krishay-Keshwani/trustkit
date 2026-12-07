"""Access review campaigns (data side): <client>/campaigns/<id>.yaml.

A campaign is built from the latest `accounts` snapshot rows of one system. Reviewers decide keep/revoke per
item; `complete` requires every item decided, writes IAM-02.M1 evidence and returns the revoke list. This module
NEVER revokes anything: the client actions the revoke list in its own systems (read-only platform rule).

`create_campaign`, `decide` and `complete` are public so the portal can call them.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .datasets import latest_snapshots, read_snapshot
from .redact import redact

SPEC = "IAM-02.M1"
Decision = Literal["keep", "revoke"]
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Item(_Strict):
    n: int = Field(ge=1)
    person_id: str | None = None
    username: str | None = None
    is_admin: bool = False
    last_login: str | None = None
    decision: Decision | None = None
    note: str = ""
    decided_at: str | None = None


class Campaign(_Strict):
    id: str
    system: str
    reviewer_role: str
    status: Literal["open", "completed"] = "open"
    created_at: str
    source_snapshots: list[str] = Field(default_factory=list)
    items: list[Item]
    completed_by: str | None = None
    completed_at: str | None = None
    evidence_id: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if not ID.match(self.id):
            raise ValueError(f"campaign id {self.id!r} must match {ID.pattern}")
        if [i.n for i in self.items] != list(range(1, len(self.items) + 1)):
            raise ValueError("items must be numbered 1..N in order")
        return self


# ----------------------------------------------------------------------------- storage
def _path(c, campaign_id: str):
    if not ID.match(campaign_id):
        raise ValueError(f"campaign id {campaign_id!r} must match {ID.pattern}")
    return c.dir / "campaigns" / f"{campaign_id}.yaml"


def load_campaign(c, campaign_id: str) -> Campaign:
    f = _path(c, campaign_id)
    if not f.exists():
        raise FileNotFoundError(f"no campaign {campaign_id!r} for {c.slug}")
    return Campaign.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))


def save_campaign(c, camp: Campaign) -> None:
    f = _path(c, camp.id)
    f.parent.mkdir(exist_ok=True)
    f.write_text(yaml.safe_dump(Campaign.model_validate(camp.model_dump()).model_dump(mode="json"), sort_keys=False,
                                allow_unicode=True), encoding="utf-8", newline="\n")


def list_campaigns(c) -> list[Campaign]:
    d = c.dir / "campaigns"
    return [Campaign.model_validate(yaml.safe_load(f.read_text(encoding="utf-8"))) for f in sorted(d.glob("*.yaml"))] \
        if d.exists() else []


# ----------------------------------------------------------------------------- operations
def _now_iso(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def create_campaign(c, system: str, reviewer_role: str | None = None, now: datetime | None = None) -> Campaign:
    """Items = accounts of `system` in the latest accounts snapshot(s), excluding already deprovisioned ones,
    ordered by (username, person_id) so numbering is stable."""
    now = now or datetime.now(timezone.utc)
    files = latest_snapshots(c.dir, "accounts")
    if not files:
        raise ValueError("no accounts snapshot (run 'trust dataset sync' or 'trust dataset import ... accounts')")
    rows, used = [], []
    for f in files:
        match = [r for r in read_snapshot(f) if str(r.get("system", "")).lower() == system.lower()
                 and str(r.get("status") or "").lower() != "deprovisioned"]
        if match:
            rows += match
            used.append(f.relative_to(c.dir).as_posix())
    if not rows:
        known = sorted({str(r.get("system")) for f in files for r in read_snapshot(f)})
        raise ValueError(f"no active accounts for system {system!r}; systems in the snapshot: {', '.join(known) or 'none'}")
    rows.sort(key=lambda r: (str(r.get("username") or ""), str(r.get("person_id") or "")))
    existing = {x.id for x in list_campaigns(c)}
    base = f"AR-{re.sub(r'[^A-Za-z0-9]+', '-', system).strip('-').lower()}-{now:%Y%m%d}"
    cid, k = base, 1
    while cid in existing:
        k += 1
        cid = f"{base}-{k}"
    items = [Item(n=i, person_id=r.get("person_id"), username=r.get("username"), is_admin=bool(r.get("is_admin")),
                  last_login=r.get("last_login")) for i, r in enumerate(rows, start=1)]
    camp = Campaign(id=cid, system=system, reviewer_role=reviewer_role or "Head of Engineering",
                    created_at=_now_iso(now), source_snapshots=used, items=items)
    save_campaign(c, camp)
    return camp


def decide(c, campaign_id: str, item: int, decision: str, note: str = "", now: datetime | None = None) -> Campaign:
    if decision not in ("keep", "revoke"):
        raise ValueError("decision must be keep or revoke")
    camp = load_campaign(c, campaign_id)
    if camp.status != "open":
        raise ValueError(f"campaign {campaign_id} is completed; decisions are final")
    if not 1 <= item <= len(camp.items):
        raise ValueError(f"item must be between 1 and {len(camp.items)}")
    it = camp.items[item - 1]
    it.decision, it.note, it.decided_at = decision, note, _now_iso(now)
    save_campaign(c, camp)
    return camp


def undecided(camp: Campaign) -> list[int]:
    return [i.n for i in camp.items if i.decision is None]


def revoke_list(camp: Campaign) -> list[Item]:
    return [i for i in camp.items if i.decision == "revoke"]


def complete(c, campaign_id: str, by: str, now: datetime | None = None) -> tuple[Campaign, list[Item]]:
    """Finalise a campaign: all items must be decided. Writes IAM-02.M1 evidence; returns (campaign, revoke list).
    Does not touch any client system."""
    now = now or datetime.now(timezone.utc)
    if not by.strip():
        raise ValueError("--by <role> is required")
    camp = load_campaign(c, campaign_id)
    if camp.status != "open":
        raise ValueError(f"campaign {campaign_id} is already completed")
    missing = undecided(camp)
    if missing:
        raise ValueError(f"{len(missing)} item(s) undecided: {', '.join(map(str, missing[:20]))}"
                         + (" ..." if len(missing) > 20 else ""))
    revoke = revoke_list(camp)
    snaps = {e.get("snapshot"): e["id"] for e in c.store.entries() if e.get("dataset") == "accounts"}
    body = {"campaign": camp.id, "system": camp.system, "reviewer_role": camp.reviewer_role,
            "completed_by": by, "completed_at": now.isoformat(timespec="seconds"),
            "created_at": camp.created_at,
            "source_snapshots": [{"path": p, "evidence": snaps.get(p)} for p in camp.source_snapshots],
            "accounts_reviewed": len(camp.items), "kept": len(camp.items) - len(revoke), "to_revoke": len(revoke),
            "admin_accounts_reviewed": sum(i.is_admin for i in camp.items),
            "decisions": [i.model_dump(mode="json") for i in camp.items],
            "revoke_list": [{"n": i.n, "person_id": i.person_id, "username": i.username, "is_admin": i.is_admin,
                             "note": i.note} for i in revoke],
            "note": "Revocations are actioned by the client in its own systems; this record does not change any system."}
    text = redact(json.dumps(body, indent=2, sort_keys=True), mask_emails=c.program.redact_emails)
    ev = c.store.add_bytes(text.encode("utf-8"), name=f"access-review-{camp.id}.json", now=now, meta={
        "source": "access-review", "spec": SPEC, "campaign": camp.id,
        "method": f"access review campaign {camp.id}: {len(camp.items)} accounts, {len(revoke)} to revoke",
        "note": f"completed by {by}"})
    camp.status, camp.completed_by, camp.completed_at, camp.evidence_id = "completed", by, body["completed_at"], ev["id"]
    save_campaign(c, camp)
    return camp, revoke
