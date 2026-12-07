from datetime import datetime, timezone

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def dt(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)
