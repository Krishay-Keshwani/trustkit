from datetime import date

import pytest
from pydantic import ValidationError

from trustportal.config import PortalConfig
from trustportal.deadlines import policy_due, training_due, due_label


def test_defaults_are_30_and_60():
    c = PortalConfig()
    assert (c.deadlines.policy_days, c.deadlines.training_days) == (30, 60)


def test_config_overrides_per_client():
    c = PortalConfig.model_validate({"deadlines": {"policy_days": 14, "training_days": 90}})
    assert (c.deadlines.policy_days, c.deadlines.training_days) == (14, 90)


def test_policy_due_counts_from_later_of_approval_and_join():
    d = policy_due("2026-10-01", "2026-12-01T09:00:00+00:00", 30, today=date(2026, 12, 15))
    assert d.date == date(2026, 12, 31) and d.state == "later"


def test_overdue_and_soon_and_boundaries():
    t = date(2026, 12, 15)
    assert due_label(policy_due("2026-11-02", "2026-01-01T00:00:00+00:00", 30, today=t)) == "Overdue since 2 Dec"
    assert due_label(training_due("2026-10-20T23:59:00+00:00", 60, today=t)) == "Due in 4 days"
    assert due_label(policy_due("2026-11-15", "2026-01-01T00:00:00+00:00", 30, today=t)) == "Due today"
    assert policy_due("2026-11-14", "2026-01-01T00:00:00+00:00", 30, today=t).state == "overdue"


def test_z_suffix_and_naive_datetime_are_utc():
    t = date(2026, 12, 15)
    assert training_due("2026-10-20T23:59:00Z", 60, today=t).date == date(2026, 12, 19)
    assert training_due("2026-10-20T23:59:00", 60, today=t).date == date(2026, 12, 19)


def test_offset_datetime_converted_to_utc():
    # 23:30 at -05:00 on the 20th is 04:30 UTC on the 21st
    d = training_due("2026-10-20T23:30:00-05:00", 60, today=date(2026, 12, 15))
    assert d.date == date(2026, 12, 20)


def test_due_tomorrow_and_later_and_days():
    t = date(2026, 12, 15)
    d = policy_due("2026-11-16", "2026-01-01", 30, today=t)
    assert d.days == 1 and d.state == "soon" and due_label(d) == "Due tomorrow"
    d = policy_due("2026-11-22", "2026-01-01", 30, today=t)
    assert d.days == 7 and due_label(d) == "Due in 7 days"
    d = policy_due("2026-11-23", "2026-01-01", 30, today=t)
    assert d.days == 8 and d.state == "later" and due_label(d) == "Due 23 Dec"


@pytest.mark.parametrize("bad", ["", "not-a-date", "2026-13-40"])
def test_invalid_date_raises_value_error(bad):
    with pytest.raises(ValueError):
        policy_due(bad, "2026-01-01", 30, today=date(2026, 12, 15))
    with pytest.raises(ValueError):
        training_due(bad, 60, today=date(2026, 12, 15))


@pytest.mark.parametrize("field", ["policy_days", "training_days"])
@pytest.mark.parametrize("val", [0, 366])
def test_config_rejects_out_of_range(field, val):
    with pytest.raises(ValidationError):
        PortalConfig.model_validate({"deadlines": {field: val}})


def test_offset_crossing_midnight_backwards():
    # 00:30 at +05:30 on 1 Dec is 19:00 UTC on 30 Nov
    assert training_due("2026-12-01T00:30:00+05:30", 0, today=date(2026, 12, 15)).date == date(2026, 11, 30)


def test_space_separated_datetime_parses():
    assert training_due("2026-12-01 09:00", 0, today=date(2026, 12, 15)).date == date(2026, 12, 1)


def test_leap_day_plus_365():
    assert training_due("2028-02-29", 365, today=date(2028, 3, 1)).date == date(2029, 2, 28)


def test_due_in_2_days():
    d = policy_due("2026-11-17", "2026-01-01", 30, today=date(2026, 12, 15))
    assert d.days == 2 and due_label(d) == "Due in 2 days"
