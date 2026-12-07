"""Endpoint-agent records: validation against the `devices` dataset contract and snapshot merging.

The agent scripts (agents/endpoint/trust-endpoint.{ps1,sh}) emit one JSON object per device.
Unknown posture values are `null`; they are never coerced to true.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

SOURCE = "endpoint-agent"
_DEVICE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{6,127}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
POSTURE_FIELDS = ("encrypted", "screen_lock", "antimalware", "firewall", "auto_update")


def parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 timestamp; naive values are taken as UTC."""
    v = value.strip()
    if v.endswith(("Z", "z")):
        v = v[:-1] + "+00:00"
    dt = datetime.fromisoformat(v)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class DeviceRecord(BaseModel):
    """One device, as reported by an endpoint agent (before pseudonymisation)."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    email: str | None = None
    person_id: str | None = None          # accepted for re-ingesting already pseudonymised rows
    os: Literal["windows", "macos", "linux"]
    os_version: str | None = None
    encrypted: bool | None = None
    screen_lock: bool | None = None
    antimalware: bool | None = None
    firewall: bool | None = None
    auto_update: bool | None = None
    last_seen: str | None = None
    source: str | None = None             # ignored; always rewritten to "endpoint-agent"

    @field_validator("os", mode="before")
    @classmethod
    def _os(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("device_id")
    @classmethod
    def _device_id(cls, v: str) -> str:
        if not _DEVICE_ID.match(v):
            raise ValueError("device_id must be 7-128 chars of [A-Za-z0-9._:-]")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("email is not a valid address")
        return v

    @field_validator(*POSTURE_FIELDS, mode="before")
    @classmethod
    def _strict_bool(cls, v: Any) -> Any:
        # Refuse "true"/"yes"/1 strings: a posture value is a real boolean or null, nothing else.
        if v is None or isinstance(v, bool):
            return v
        raise ValueError("must be true, false or null")

    @field_validator("last_seen")
    @classmethod
    def _last_seen(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            return parse_ts(v).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ValueError("last_seen must be an ISO-8601 timestamp") from exc

    def row(self) -> dict[str, Any]:
        d = self.model_dump()
        d.pop("source", None)
        if d.get("person_id") is None:
            d.pop("person_id")
        if d.get("email") is None:
            d.pop("email")
        d["source"] = SOURCE
        return d


def decode_payload(data: bytes) -> str:
    """Decode agent output. Windows PowerShell redirection writes UTF-16 LE with a BOM."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def parse_payload(text: str) -> list[Any]:
    """A file holds one JSON object, a JSON list of objects, or JSON lines."""
    text = text.strip()
    if not text:
        return []
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        out = []
        for n, line in enumerate(text.splitlines(), start=1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"line {n}: not valid JSON ({exc.msg})") from exc
        return out
    return doc if isinstance(doc, list) else [doc]


def validate_records(items: list[Any], origin: str = "") -> tuple[list[DeviceRecord], list[str]]:
    """Returns (valid records, error lines). Error lines never include field values."""
    good: list[DeviceRecord] = []
    errors: list[str] = []
    for i, item in enumerate(items, start=1):
        where = f"{origin}#{i}" if origin else f"#{i}"
        if not isinstance(item, dict):
            errors.append(f"{where}: record must be a JSON object")
            continue
        try:
            good.append(DeviceRecord.model_validate(item))
        except ValidationError as exc:
            msgs = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'record'}: {e['msg']}" for e in exc.errors())
            errors.append(f"{where}: {msgs}")
    return good, errors


def _key(row: dict) -> datetime:
    ts = row.get("last_seen")
    try:
        return parse_ts(ts) if ts else datetime.min.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def merge_devices(previous: list[dict], incoming: list[dict]) -> list[dict]:
    """Merge by device_id; the record with the newest last_seen wins (ties: incoming wins).

    Devices only present in `previous` are kept, so the written snapshot is always complete.
    """
    merged: dict[str, dict] = {}
    for row in previous:
        if row.get("device_id"):
            merged[row["device_id"]] = row
    for row in incoming:
        old = merged.get(row["device_id"])
        if old is None or _key(row) >= _key(old):
            row = dict(row)
            if old and not row.get("email") and not row.get("person_id") and old.get("person_id"):
                row["person_id"] = old["person_id"]      # keep the owner when a newer report omits it
            merged[row["device_id"]] = row
    return [merged[k] for k in sorted(merged)]
