"""Task deadline arithmetic for the portal. Pure: no I/O, no portal state."""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from typing import Literal

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SOON_DAYS = 7


@dataclass(frozen=True)
class Due:
    date: _dt.date
    state: Literal["overdue", "soon", "later"]
    days: int  # (due_date - today).days; negative when overdue


def _to_date(value: str) -> _dt.date:
    """ISO date or ISO datetime (offset / trailing Z / naive=UTC) -> UTC date."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty date string")
    s = value.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    if "T" not in s and " " not in s:
        return _dt.date.fromisoformat(s)
    dt = _dt.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc).date()


def _make(due: _dt.date, today: _dt.date) -> Due:
    days = (due - today).days
    state = "overdue" if days < 0 else "soon" if days <= _SOON_DAYS else "later"
    return Due(date=due, state=state, days=days)


def policy_due(approved_at: str, user_created_at: str, days: int, today: _dt.date) -> Due:
    start = max(_to_date(approved_at), _to_date(user_created_at))
    return _make(start + _dt.timedelta(days=days), today)


def training_due(user_created_at: str, days: int, today: _dt.date) -> Due:
    return _make(_to_date(user_created_at) + _dt.timedelta(days=days), today)


def due_label(d: Due) -> str:
    on = f"{d.date.day} {_MONTHS[d.date.month - 1]}"
    if d.state == "overdue":
        return f"Overdue since {on}"
    if d.days == 0:
        return "Due today"
    if d.days == 1:
        return "Due tomorrow"
    if d.state == "soon":
        return f"Due in {d.days} days"
    return f"Due {on}"
