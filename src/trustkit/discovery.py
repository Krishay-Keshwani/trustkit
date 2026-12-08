"""SaaS / AI discovery: classify observed apps against a curated list and propose vendors.

Proposals only. Nothing here writes to the vendor register or the AI systems register.

Suggested vendor tier (documented rule, see TIER_RULE):
  base tier from default data sensitivity: high -> 1, medium -> 2, low -> 3
  unknown product (not in the curated list) -> treated as medium (tier 2) and flagged `known: false`
  25 or more users -> one tier more critical (never below 1)
  AI tools use their typical data risk as the sensitivity.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .catalog import catalog_dir
from .datasets import latest_snapshots, read_snapshot, write_snapshot

Level = Literal["low", "medium", "high"]
TIER_RULE = ("Tier 1 = critical vendor, 2 = important, 3 = standard. Base tier from default data sensitivity "
             "(high -> 1, medium -> 2, low -> 3); products not in the curated list count as medium (2) and are "
             "marked known: false for manual review; 25 or more users moves the vendor one tier up (never above "
             "tier 1). AI tools use their typical data risk. This is a starting suggestion, not a decision.")
USER_BUMP_THRESHOLD = 25
KINDS = {"oauth": "oauth-grant", "sso": "sso-app", "expense": "expense"}
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")
_COLUMN_GUESSES = {
    "app": ["app", "app name", "application", "application name", "merchant", "product", "service", "name", "client name"],
    "vendor": ["vendor", "vendor name", "publisher", "supplier", "developer", "company"],
    "users": ["users", "user count", "users count", "number of users", "total users", "num users"],
    "user": ["user", "user email", "email", "user name", "username", "account"],
    "first_seen": ["first seen", "first_seen", "date", "granted", "granted at", "created", "first used"],
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SaasEntry(_Strict):
    name: str
    vendor: str
    category: str
    data_sensitivity: Level
    domains: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    trust_url: str = ""


class AiEntry(_Strict):
    name: str
    vendor: str
    category: str
    data_risk: Level
    domains: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    risk_note: str = ""


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64] or "unknown"


@dataclass
class Known:
    name: str
    vendor: str
    category: str
    sensitivity: Level
    is_ai: bool
    trust_url: str = ""
    note: str = ""


class KnowledgeBase:
    def __init__(self, root: Path | None = None):
        d = Path(root or catalog_dir()) / "discovery"
        self.by_name: dict[str, Known] = {}
        self.by_domain: dict[str, Known] = {}
        self.entries: list[Known] = []
        for fname, model, is_ai in (("ai-vendors.yaml", AiEntry, True), ("saas-vendors.yaml", SaasEntry, False)):
            f = d / fname
            if not f.exists():
                continue
            for raw in yaml.safe_load(f.read_text(encoding="utf-8")) or []:
                e = model.model_validate(raw)
                k = Known(e.name, e.vendor, e.category, e.data_risk if is_ai else e.data_sensitivity, is_ai,
                          getattr(e, "trust_url", ""), getattr(e, "risk_note", ""))
                self.entries.append(k)
                for n in [e.name, *e.aliases]:
                    self.by_name.setdefault(norm(n), k)
                for dom in e.domains:
                    self.by_domain.setdefault(dom.lower(), k)

    def classify(self, *candidates: str | None) -> Known | None:
        """Match by exact (normalised) name/alias first, then by longest domain suffix."""
        texts = [c for c in candidates if c and c.strip()]
        for t in texts:
            hit = self.by_name.get(norm(t))
            if hit:
                return hit
        best: tuple[int, Known] | None = None
        for t in texts:
            for host in _DOMAIN.findall(t.lower()):
                labels = host.split(".")
                for i in range(len(labels) - 1):
                    suffix = ".".join(labels[i:])
                    k = self.by_domain.get(suffix)
                    if k and (best is None or len(suffix) > best[0]):
                        best = (len(suffix), k)
                        break
        return best[1] if best else None


# ----------------------------------------------------------------------------- observations
@dataclass
class Observation:
    app: str
    vendor: str | None
    evidence: str
    users: int | None = None
    first_seen: str | None = None
    is_ai: bool = False
    category: str | None = None


def _int(v: Any) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(str(v).replace(",", "").strip())
    except ValueError:
        return None


def collect_observations(client_dir: Path) -> list[Observation]:
    obs: list[Observation] = []
    for snap in latest_snapshots(client_dir, "apps"):
        for r in read_snapshot(snap):
            if r.get("app"):
                obs.append(Observation(str(r["app"]), r.get("vendor"), "app-inventory", _int(r.get("users")),
                                       r.get("first_seen"), r.get("is_ai") is True, r.get("category")))
    for snap in latest_snapshots(client_dir, "vendors_discovered"):
        for r in read_snapshot(snap):
            name = r.get("app") or r.get("vendor")
            if name:
                obs.append(Observation(str(name), r.get("vendor"), str(r.get("evidence") or "discovered"),
                                       _int(r.get("users")), r.get("first_seen")))
    accounts: dict[str, set[str]] = {}
    for snap in latest_snapshots(client_dir, "accounts"):
        for r in read_snapshot(snap):
            system = r.get("system")
            if system and r.get("status") != "deprovisioned":
                accounts.setdefault(str(system), set()).add(str(r.get("person_id") or r.get("username") or id(r)))
    for system, people in accounts.items():
        obs.append(Observation(system, None, "account", len(people)))
    return obs


# ----------------------------------------------------------------------------- CSV import
def _pick(header: list[str], mapping: dict[str, str], field_name: str) -> str | None:
    if field_name in mapping:
        col = mapping[field_name]
        if col not in header:
            raise ValueError(f"CSV is missing column {col!r}; found: {', '.join(header)}")
        return col
    lowered = {h.strip().lower(): h for h in header}
    for guess in _COLUMN_GUESSES[field_name]:
        if guess in lowered:
            return lowered[guess]
    return None


def import_discovery_csv(c, file: Path, kind: str, mapping: dict[str, str], now: datetime | None = None) -> dict:
    """Aggregate a CSV (one row per grant/login/charge) into vendors_discovered rows, one per app.

    Individual user identifiers are only counted (distinct) and never stored.
    """
    if kind not in KINDS:
        raise ValueError(f"--kind must be one of {', '.join(KINDS)}")
    unknown = set(mapping) - set(_COLUMN_GUESSES)
    if unknown:
        raise ValueError(f"--map fields must be among {', '.join(_COLUMN_GUESSES)}; got {', '.join(sorted(unknown))}")
    with Path(file).open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        cols = {f: _pick(header, mapping, f) for f in _COLUMN_GUESSES}
        if not cols["app"]:
            raise ValueError(f"cannot find the app column; use --map app=\"Column\"; found: {', '.join(header)}")
        agg: dict[str, dict] = {}
        for rec in reader:
            app = (rec.get(cols["app"]) or "").strip()
            if not app:
                continue
            a = agg.setdefault(norm(app) or app, {"app": app, "vendor": None, "users": set(), "count": None, "first": None})
            if cols["vendor"] and (rec.get(cols["vendor"]) or "").strip():
                a["vendor"] = rec[cols["vendor"]].strip()
            if cols["user"] and (rec.get(cols["user"]) or "").strip():
                a["users"].add(rec[cols["user"]].strip().lower())
            if cols["users"]:
                n = _int(rec.get(cols["users"]))
                if n is not None:
                    a["count"] = max(a["count"] or 0, n)
            if cols["first_seen"] and (rec.get(cols["first_seen"]) or "").strip():
                v = rec[cols["first_seen"]].strip()
                a["first"] = v if a["first"] is None or v < a["first"] else a["first"]
    source = f"discovery-{kind}"
    rows = [{"vendor": a["vendor"], "app": a["app"], "evidence": KINDS[kind],
             "users": len(a["users"]) if a["users"] else a["count"], "first_seen": a["first"], "source": source}
            for a in sorted(agg.values(), key=lambda x: x["app"].lower())]
    return write_snapshot(c.dir, c.store, c.program, "vendors_discovered", source, rows, now=now,
                          method=f"{kind} export {Path(file).name}: {len(rows)} apps (read-only import)")


# ----------------------------------------------------------------------------- proposals
def suggest_tier(sensitivity: Level, users: int | None, known: bool) -> tuple[int, str]:
    base = {"high": 1, "medium": 2, "low": 3}[sensitivity]
    why = f"{sensitivity} data sensitivity -> tier {base}" + ("" if known else " (unknown product, assumed medium)")
    tier = base
    if users is not None and users >= USER_BUMP_THRESHOLD and tier > 1:
        tier -= 1
        why += f"; {users} users (>= {USER_BUMP_THRESHOLD}) -> tier {tier}"
    return tier, why


def build_proposals(kb: KnowledgeBase, observations: list[Observation], skip_vendors: set[str] | None = None) -> list[dict]:
    skip = skip_vendors or set()
    groups: dict[str, dict] = {}
    for o in observations:
        k = kb.classify(o.app, o.vendor)
        key = ("known:" + k.name) if k else "unknown:" + (norm(o.app) or norm(o.vendor))
        g = groups.setdefault(key, {"known": k, "app": o.app, "vendor": o.vendor, "evidence": set(), "users": None,
                                    "first_seen": None, "is_ai": False, "category": None})
        g["evidence"].add(o.evidence)
        if o.users is not None:
            g["users"] = max(g["users"] or 0, o.users)
        if o.first_seen and (g["first_seen"] is None or str(o.first_seen) < g["first_seen"]):
            g["first_seen"] = str(o.first_seen)
        g["is_ai"] = g["is_ai"] or o.is_ai
        g["category"] = g["category"] or o.category
        g["vendor"] = g["vendor"] or o.vendor
    out = []
    for g in groups.values():
        k: Known | None = g["known"]
        vendor = k.vendor if k else (g["vendor"] or g["app"])
        if norm(vendor) in skip or norm(k.name if k else g["app"]) in skip:
            continue
        sensitivity: Level = k.sensitivity if k else "medium"
        tier, why = suggest_tier(sensitivity, g["users"], k is not None)
        out.append({
            "vendor": vendor, "app": k.name if k else g["app"], "evidence": sorted(g["evidence"]),
            "users": g["users"], "is_ai": bool(k.is_ai if k else g["is_ai"]), "known": k is not None,
            "category": k.category if k else (g["category"] or "unknown"),
            "data_sensitivity": sensitivity, "suggested_tier": tier, "tier_reason": why,
            "trust_url": (k.trust_url if k else "") or None, "first_seen": g["first_seen"],
        })
    return sorted(out, key=lambda p: (p["suggested_tier"], -(p["users"] or 0), p["app"].lower()))


def ai_proposals(kb: KnowledgeBase, proposals: list[dict], skip_ids: set[str] | None = None) -> list[dict]:
    notes = {k.name: k.note for k in kb.entries if k.is_ai}
    out = []
    for p in proposals:
        if not p["is_ai"]:
            continue
        sid = slugify(p["app"])
        if norm(sid) in (skip_ids or set()):
            continue
        out.append({
            "id": sid, "name": p["app"], "vendor": p["vendor"], "model": None, "purpose": "",
            "data_shared": [], "personal_data": None, "suggested_risk_tier": "limited", "role": "deployer",
            "users": p["users"], "evidence": p["evidence"], "typical_data_risk": p["data_sensitivity"],
            "risk_note": notes.get(p["app"], ""),
            "needs": ["purpose", "data_shared", "personal_data", "risk_tier", "human_oversight", "approved_by", "approved_at", "review_due"],
        })
    return out


def registered_names(client_dir: Path, rel: str, keys: tuple[str, ...], key_field: str) -> set[str]:
    f = Path(client_dir) / rel
    if not f.exists():
        return set()
    data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    items = data if isinstance(data, list) else (data.get(key_field) or data.get("vendors") or [])
    names = set()
    for it in items:
        if isinstance(it, dict):
            for k in keys:
                if it.get(k):
                    names.add(norm(str(it[k])))
    return names


def run_discovery(c, now: datetime | None = None, kb: KnowledgeBase | None = None) -> tuple[list[dict], list[dict]]:
    now = now or datetime.now(timezone.utc)
    kb = kb or KnowledgeBase()
    skip = (registered_names(c.dir, "vendors/register.yaml", ("vendor", "name", "app"), "vendors"))
    skip_ai = registered_names(c.dir, "ai-systems/register.yaml", ("id",), "systems")
    props = build_proposals(kb, collect_observations(c.dir), skip)
    header = {"generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "status": "PROPOSALS ONLY - not added to any register",
              "tier_rule": TIER_RULE}
    (c.dir / "vendors").mkdir(parents=True, exist_ok=True)
    (c.dir / "vendors" / "proposed.yaml").write_text(
        yaml.safe_dump({**header, "proposals": props}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    ai = ai_proposals(kb, props, skip_ai)
    write_ai_proposals(c.dir, ai, header)
    return props, ai


def write_ai_proposals(client_dir: Path, ai: list[dict], header: dict) -> Path:
    d = Path(client_dir) / "ai-systems"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "proposed.yaml"
    head = {k: v for k, v in header.items() if k != "tier_rule"}
    head["note"] = ("Provisional. The EU AI Act style risk tier depends on the use case (for example hiring or credit "
                    "decisions are high-risk). A human must copy an entry into register.yaml and complete the needs list.")
    f.write_text(yaml.safe_dump({**head, "proposals": ai}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return f
