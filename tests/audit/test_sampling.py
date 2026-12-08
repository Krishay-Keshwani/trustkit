import json
import random
from datetime import date

import pytest

from audit_helpers import NOW, dt
from trustkit.cli import main
from trustkit.commands._util import ctx
from trustkit.datasets import write_snapshot
from trustkit.sampling import draw_sample, parse_day, parse_where
from trustkit.status import datasets_present

CHANGES = [{"system": "github", "repo": "api", "change_id": f"PR-{i:03d}", "author": f"dev{i % 3}", "approvals": i % 2,
            "merged_at": f"2026-0{1 + i // 10}-{1 + i % 10:02d}T12:00:00Z", "ticket_ref": None}
           for i in range(30)]                                       # Jan, Feb, Mar 2026; 10 per month


@pytest.fixture
def seeded(acme):
    c = ctx(acme)
    write_snapshot(c.dir, c.store, c.program, "changes", "github", [dict(r) for r in CHANGES], now=dt(2026, 4, 1))
    return c


def ids(res):
    return [r["change_id"] for r in res["sample"]]


def test_same_inputs_same_sample_and_order_independent(seeded, acme):
    a = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 5, 42, "CHG-01.M1", now=NOW)
    b = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 5, 42, "CHG-01.M1", now=NOW)
    assert ids(a) == ids(b) and len(ids(a)) == 5 and a["population"] == 30
    assert a["body"]["population_sha256"] == b["body"]["population_sha256"]
    # a second client with the same rows in reversed order gives the same sample
    c2 = ctx(acme)
    (c2.dir / "datasets" / "changes" / "github" / "2026-04-01.jsonl").unlink()
    write_snapshot(c2.dir, c2.store, c2.program, "changes", "github", [dict(r) for r in reversed(CHANGES)], now=dt(2026, 4, 1))
    c3 = draw_sample(c2, "changes", date(2026, 1, 1), date(2026, 3, 31), 5, 42, "CHG-01.M1", now=NOW)
    assert ids(c3) == ids(a)
    assert ids(draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 5, 43, "CHG-01.M1", now=NOW)) != ids(a)


def test_matches_documented_method(seeded):
    res = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 4, 7, "CHG-01.M1", now=NOW)
    pop = sorted((json.dumps(r, sort_keys=True) for r in CHANGES))
    idx = sorted(random.Random(7).sample(range(30), 4))
    assert [r["population_index"] for r in res["sample"]] == [i + 1 for i in idx]
    assert [json.loads(pop[i])["change_id"] for i in idx] == ids(res)


def test_window_and_where_filters(seeded):
    res = draw_sample(seeded, "changes", date(2026, 2, 1), date(2026, 2, 28), 100, "s", "CHG-01.M1", now=NOW)
    assert res["population"] == 10 and len(res["sample"]) == 10
    assert "all items selected" in res["body"]["note"]
    assert all(r["merged_at"].startswith("2026-02") for r in res["sample"])
    w = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 3, 1, "CHG-01.M1",
                    parse_where(["author=DEV1", "approvals=1"]), now=NOW)
    assert w["population"] == 5 and all(r["author"] == "dev1" and r["approvals"] == 1 for r in w["sample"])
    assert w["body"]["filters"] == [{"field": "author", "value": "DEV1"}, {"field": "approvals", "value": "1"}]
    edge = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 1, 1), 5, 1, "CHG-01.M1", now=NOW)
    assert edge["population"] == 1                                    # inclusive bounds


def test_evidence_record(seeded):
    res = draw_sample(seeded, "changes", date(2026, 1, 1), date(2026, 3, 31), 5, "audit-2026", "CHG-01.M1", now=NOW)
    e = seeded.store.entries()[-1]
    assert e["id"] == res["evidence"]["id"] and e["spec"] == "CHG-01.M1" and e["sample"] is True
    assert e["population"] == 30 and e["records"] == 5 and e["seed"] == "audit-2026"
    assert "dataset" not in e                                          # must not look like a dataset snapshot
    assert datasets_present(seeded.store.entries()) == {"dataset:changes"}
    body = json.loads((seeded.dir / "evidence" / e["path"]).read_text(encoding="utf-8"))
    assert body["population_count"] == 30 and body["sample_size"] == 5 and body["seed"] == "audit-2026"
    assert "random.Random(seed).sample" in body["method"] and body["date_field"] == "merged_at"
    assert body["source_snapshots"][0]["evidence"] == "EV-000001"
    assert seeded.store.verify() == []


def test_validation(seeded):
    d = (date(2026, 1, 1), date(2026, 3, 31))
    with pytest.raises(ValueError, match="automated"):
        draw_sample(seeded, "changes", *d, 5, 1, "CHG-01.A1")
    with pytest.raises(ValueError, match="unknown evidence spec"):
        draw_sample(seeded, "changes", *d, 5, 1, "NOPE.M1")
    with pytest.raises(ValueError, match="at least 1"):
        draw_sample(seeded, "changes", *d, 0, 1, "CHG-01.M1")
    with pytest.raises(ValueError, match="no snapshot"):
        draw_sample(seeded, "findings", *d, 5, 1, "CHG-01.M1")
    with pytest.raises(ValueError, match="dataset must be"):
        draw_sample(seeded, "devices", *d, 5, 1, "CHG-01.M1")
    with pytest.raises(ValueError, match="field=value"):
        parse_where(["oops"])
    assert seeded.store.entries()[-1]["id"] == "EV-000001"              # nothing written on failure


def test_empty_population_is_recorded(seeded):
    res = draw_sample(seeded, "changes", date(2027, 1, 1), date(2027, 3, 31), 5, 1, "CHG-01.M1", now=NOW)
    assert res["population"] == 0 and res["sample"] == []


def test_rows_without_date_are_counted_not_sampled(acme):
    c = ctx(acme)
    rows = [{"incident_id": "a", "detected_at": "2026-02-01T00:00:00Z"}, {"incident_id": "b", "detected_at": None}]
    write_snapshot(c.dir, c.store, c.program, "incidents", "register", rows, now=dt(2026, 4, 1))
    res = draw_sample(c, "incidents", date(2026, 1, 1), date(2026, 12, 31), 5, 1, "CHG-01.M1", now=NOW)
    assert res["population"] == 1 and res["body"]["excluded_no_date"] == 1


def test_parse_day():
    assert parse_day("2026-03-04T23:30:00-05:00") == date(2026, 3, 5)     # converted to UTC
    assert parse_day("2026-03-04") == date(2026, 3, 4) and parse_day(None) is None and parse_day("junk") is None


def test_cli(seeded, capsys):
    argv = ["--no-git", "sample", "acme", "--dataset", "changes", "--from", "2026-01-01", "--to", "2026-03-31",
            "--size", "5", "--seed", "9", "--spec", "CHG-01.M1", "--where", "author=dev0"]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "population 10, sample 5, seed 9" in out and "CHG-01.M1" in out
    assert main(argv[:-2] + ["--spec", "CHG-01.A1"]) == 2
    assert main(argv[:argv.index("--dataset")] + ["--dataset", "changes", "--from", "2026-01-01", "--to", "2026-03-31",
                                                  "--size", "0", "--seed", "1", "--spec", "CHG-01.M1"]) == 2
