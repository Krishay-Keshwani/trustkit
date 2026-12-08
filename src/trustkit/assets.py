"""Asset register built from the latest dataset snapshots (devices, repos, apps, accounts) plus assets/manual.yaml.

Read-only over the client folder. Accounts are summarised per system (counts only; no usernames).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import Field

from .datasets import latest_snapshots, read_snapshot
from .regutil import Strict, load_register, md_table

STALE_DEVICE_DAYS = 30


class ManualAsset(Strict):
    id: str
    name: str
    type: str                                   # laptop, server, data-store, facility, saas, other ...
    owner_role: str
    classification: Literal["public", "internal", "confidential", "restricted"] | None = None
    location: str | None = None
    notes: str | None = None


class ManualAssets(Strict):
    assets: list[ManualAsset] = Field(default_factory=list)


def manual_path(client_dir: Path) -> Path:
    return Path(client_dir) / "assets" / "manual.yaml"


def _rows(client_dir: Path, dataset: str) -> list[dict]:
    out: list[dict] = []
    for f in latest_snapshots(client_dir, dataset):
        out += read_snapshot(f)
    return out


def _parse(ts) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def build(c, now: datetime) -> tuple[str, dict[str, int]]:
    devices, repos, apps = (_rows(c.dir, d) for d in ("devices", "repos", "apps"))
    accounts = _rows(c.dir, "accounts")
    manual = load_register(manual_path(c.dir), ManualAssets, "assets/manual.yaml").assets if manual_path(c.dir).exists() else []
    if not (devices or repos or apps or accounts or manual):
        raise ValueError("no asset sources: sync or import devices/repos/apps/accounts datasets, or create assets/manual.yaml")

    cutoff = now - timedelta(days=STALE_DEVICE_DAYS)
    stale = sum(1 for d in devices if (t := _parse(d.get("last_seen"))) and t < cutoff)
    systems: dict[str, dict[str, int]] = defaultdict(lambda: {"accounts": 0, "admins": 0, "no_mfa": 0})
    for a in accounts:
        s = systems[str(a.get("system") or "unknown")]
        s["accounts"] += 1
        s["admins"] += bool(a.get("is_admin"))
        s["no_mfa"] += a.get("mfa") is False
    counts = {"devices": len(devices), "devices_unencrypted": sum(d.get("encrypted") is False for d in devices),
              "devices_stale": stale, "repos": len(repos), "repos_unprotected": sum(r.get("protected") is False for r in repos),
              "apps": len(apps), "apps_ai": sum(bool(a.get("is_ai")) for a in apps), "systems": len(systems),
              "accounts": len(accounts), "manual": len(manual)}
    counts["total"] = counts["devices"] + counts["repos"] + counts["apps"] + counts["systems"] + counts["manual"]

    def section(title: str, headers: list[str], rows: list[list], missing: str) -> list[str]:
        return [f"## {title}", "", md_table(headers, rows) if rows else missing, ""]

    L = [f"# Asset register: {c.program.name}", "",
         f"Generated {now:%Y-%m-%d %H:%M} UTC from the latest dataset snapshots and assets/manual.yaml. "
         "Readiness evidence for asset inventory; not an audit opinion.", "", "## Summary", "",
         f"- Devices: {counts['devices']} (not encrypted: {counts['devices_unencrypted']}, not seen in {STALE_DEVICE_DAYS} days: {stale})",
         f"- Repositories: {counts['repos']} (not protected: {counts['repos_unprotected']})",
         f"- Applications: {counts['apps']} (AI apps: {counts['apps_ai']})",
         f"- Systems: {counts['systems']} (accounts: {counts['accounts']})",
         f"- Manual assets: {counts['manual']}", f"- Total assets listed: {counts['total']}", ""]
    L += section("Devices", ["Device", "Person", "OS", "Version", "Encrypted", "Last seen", "Source"],
                 [[d.get("device_id"), d.get("person_id"), d.get("os"), d.get("os_version"), d.get("encrypted"),
                   d.get("last_seen"), d.get("source")] for d in devices], "No devices snapshot.")
    L += section("Repositories", ["System", "Repository", "Visibility", "Protected", "Required reviews", "Source"],
                 [[r.get("system"), r.get("repo"), r.get("visibility"), r.get("protected"), r.get("required_reviews"),
                   r.get("source")] for r in repos], "No repos snapshot.")
    L += section("Applications", ["Application", "Vendor", "Category", "Users", "AI", "Source"],
                 [[a.get("app"), a.get("vendor"), a.get("category"), a.get("users"), a.get("is_ai"), a.get("source")]
                  for a in apps], "No apps snapshot.")
    L += section("Systems (from accounts)", ["System", "Accounts", "Admins", "Accounts without MFA"],
                 [[k, v["accounts"], v["admins"], v["no_mfa"]] for k, v in sorted(systems.items())], "No accounts snapshot.")
    L += section("Manual assets", ["ID", "Name", "Type", "Owner", "Classification", "Location", "Notes"],
                 [[m.id, m.name, m.type, m.owner_role, m.classification, m.location, m.notes] for m in manual],
                 "No assets/manual.yaml.")
    return "\n".join(L), counts
