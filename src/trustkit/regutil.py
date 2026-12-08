"""Shared helpers for the program registers (policies, risks, vendors, privacy, assets)."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from .redact import redact

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
M = TypeVar("M", bound=BaseModel)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def today_of(now: datetime | None) -> date:
    return (now or utcnow()).date()


def stamp(now: datetime | None) -> str:
    return f"{now or utcnow():%Y%m%d-%H%M%S}"


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def has_email(text: str) -> bool:
    return bool(EMAIL.search(text))


def reject_email_role(value: str, what: str) -> str:
    if "@" in value:
        raise ValueError(f"{what} must be a role or person_id, not an email address")
    return value


def fmt_errors(exc: ValidationError) -> str:
    """Field paths and messages only; never echo the offending input values."""
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())


def parse_register(text: str, model: type[M], label: str) -> M:
    if has_email(text):
        raise ValueError(f"{label}: contains an email address; use a role or person_id instead")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"{label}: invalid YAML ({type(exc).__name__})") from None
    try:
        return model.model_validate(data if data is not None else {})
    except ValidationError as exc:
        raise ValueError(f"{label}: {fmt_errors(exc)}") from None


def load_register(path: Path, model: type[M], label: str | None = None) -> M:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing")
    return parse_register(path.read_text(encoding="utf-8"), model, label or path.name)


def dump_yaml(data: Any, header: str = "") -> str:
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="json", exclude_none=True)
    return header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def add_manual_evidence(c, text: str, *, name: str, spec: str, method: str, note: str = "",
                        now: datetime | None = None) -> dict:
    """Register text as manual evidence for `spec` (redacted first; the only evidence write path)."""
    s = c.catalog.evidence_spec(spec)
    if s.kind != "manual":
        raise ValueError(f"{spec} is automated; it cannot take register evidence")
    data = redact(text, mask_emails=True).encode("utf-8")
    return c.store.add_bytes(data, name=name, now=now, meta={
        "source": "manual", "spec": spec, "method": method, "note": note})


def write_report(c, prefix: str, text: str, now: datetime | None = None) -> Path:
    out = c.dir / "reports" / f"{prefix}-{stamp(now)}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(redact(text, mask_emails=True), encoding="utf-8", newline="\n")
    return out


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        return str("" if v is None else v).replace("|", "/").replace("\n", " ")
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)
