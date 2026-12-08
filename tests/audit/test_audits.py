import csv
import io
from datetime import date

import pytest
import yaml
from pydantic import ValidationError

from audit_helpers import NOW
from trustkit import audits as A
from trustkit.cli import main
from trustkit.client import client_dir


def _evidence(c):
    return c.store.add_bytes(b"policy v1", name="policy.txt", now=NOW, meta={"source": "manual", "spec": "POL-01.M1"})


def test_create_and_validation(c):
    a = A.create_audit(c, "soc2-2026", "soc2-2017", "soc2-type2", "Example & Co", date(2026, 1, 1), date(2026, 6, 30))
    assert a.status == "planning"
    data = yaml.safe_load((c.dir / "audits" / "soc2-2026.yaml").read_text(encoding="utf-8"))
    assert data["type"] == "soc2-type2" and data["requests"] == [] and data["period_start"] == "2026-01-01"
    with pytest.raises(FileExistsError):
        A.create_audit(c, "soc2-2026", "soc2-2017", "soc2-type2", "X", date(2026, 1, 1), date(2026, 6, 30))
    with pytest.raises(ValidationError):      # type II needs a period
        A.create_audit(c, "t2", "soc2-2017", "soc2-type2", "X")
    with pytest.raises(ValueError):           # framework not in scope
        A.create_audit(c, "other", "pci-dss-4", "other", "X")
    with pytest.raises(ValueError):           # path traversal in id
        A.create_audit(c, "../evil", "soc2-2017", "other", "X")


def test_strict_schema_rejects_unknown_keys(c):
    with pytest.raises(ValidationError):
        A.Audit.model_validate({"id": "a", "framework": "f", "type": "other", "firm": "x", "bogus": 1})
    with pytest.raises(ValidationError):
        A.Audit.model_validate({"id": "a", "framework": "f", "type": "soc9", "firm": "x"})


def test_request_lifecycle(c):
    A.create_audit(c, "iso-s1", "iso27001-2022", "iso-stage1", "CertBody")
    r1 = A.add_request(c, "iso-s1", "Latest access review", date(2026, 12, 10), ["IAM-02"])
    r2 = A.add_request(c, "iso-s1", "Signed policies", date(2026, 12, 20), ["POL-01"])
    assert (r1.id, r2.id) == ("PBC-001", "PBC-002")
    with pytest.raises(ValueError, match="unknown control"):
        A.add_request(c, "iso-s1", "x request", date(2026, 12, 20), ["NOPE-1"])
    with pytest.raises(ValueError, match="unknown evidence"):
        A.provide(c, "iso-s1", "PBC-002", ["EV-000099"])
    assert A.load_audit(c, "iso-s1").requests[1].status == "open"        # failed provide changed nothing
    e = _evidence(c)
    r = A.provide(c, "iso-s1", "PBC-002", [e["id"]], "see attached", today=date(2026, 12, 18))
    assert (r.status, r.evidence_ids, r.provided_at) == ("provided", ["EV-000001"], date(2026, 12, 18))
    with pytest.raises(ValueError, match="no evidence"):
        A.close_request(c, "iso-s1", "PBC-001")
    assert A.close_request(c, "iso-s1", "PBC-002").status == "accepted"
    assert A.close_request(c, "iso-s1", "PBC-002", accepted=False, notes="needs signature").status == "rejected"
    with pytest.raises(ValueError, match="no request"):
        A.provide(c, "iso-s1", "PBC-009", ["EV-000001"])


def test_sla_and_pbc_export(c):
    A.create_audit(c, "iso-s1", "iso27001-2022", "iso-stage1", "CertBody")
    for text, due in [("Overdue item", date(2026, 12, 1)), ("Soon item", date(2026, 12, 9)),
                      ("Later item", date(2026, 12, 30)), ("Done on time", date(2026, 12, 5)),
                      ("Done late", date(2026, 12, 2))]:
        A.add_request(c, "iso-s1", text, due)
    e = _evidence(c)
    A.provide(c, "iso-s1", "PBC-004", [e["id"]], today=date(2026, 12, 4))
    A.provide(c, "iso-s1", "PBC-005", [e["id"]], today=date(2026, 12, 4))
    today = date(2026, 12, 8)
    sla = {r["id"]: r["sla"] for r in A.pbc_rows(A.load_audit(c, "iso-s1"), today)}
    assert sla == {"PBC-001": "overdue by 7d", "PBC-002": "due soon", "PBC-003": "on track",
                   "PBC-004": "met", "PBC-005": "late by 2d"}
    out = A.export_pbc(c, "iso-s1", today)
    md = (c.dir / out["md"]).read_text(encoding="utf-8")
    assert "not an audit opinion" in md and "| PBC-001 | Overdue item |" in md
    rows = list(csv.DictReader(io.StringIO((c.dir / out["csv"]).read_text(encoding="utf-8"))))
    assert [r["id"] for r in rows][0] == "PBC-001" and rows[2]["id"] == "PBC-004" and rows[2]["evidence_ids"] == "EV-000001"


def test_cli_flow(acme, capsys):
    base = ["--no-git"]
    assert main(base + ["audit", "create", acme, "soc2-t2", "--framework", "soc2-2017", "--type", "soc2-type2",
                        "--firm", "Auditors LLP", "--period-start", "2026-01-01", "--period-end", "2026-06-30"]) == 0
    assert main(base + ["audit", "request", "add", acme, "soc2-t2", "--text", "Access review Q1",
                        "--due", "2026-07-15", "--controls", "IAM-02"]) == 0
    f = client_dir(acme) / "x.txt"
    f.write_text("review", encoding="utf-8")
    assert main(base + ["evidence", "add", acme, str(f), "--spec", "IAM-02.M1"]) == 0
    assert main(base + ["audit", "request", "provide", acme, "soc2-t2", "PBC-001", "--evidence", "EV-000001"]) == 0
    assert main(base + ["audit", "request", "provide", acme, "soc2-t2", "PBC-001", "--evidence", "EV-000042"]) == 2
    assert main(base + ["audit", "request", "close", acme, "soc2-t2", "PBC-001", "--accept"]) == 0
    capsys.readouterr()
    assert main(base + ["audit", "list", acme]) == 0
    assert "soc2-t2" in capsys.readouterr().out
    assert main(base + ["audit", "show", acme, "soc2-t2"]) == 0
    assert "accepted" in capsys.readouterr().out
    assert main(base + ["audit", "pbc", acme, "soc2-t2"]) == 0
    assert len(list((client_dir(acme) / "pbc").glob("soc2-t2-pbc-*.csv"))) == 1
    assert main(base + ["audit", "show", acme, "missing"]) == 2
