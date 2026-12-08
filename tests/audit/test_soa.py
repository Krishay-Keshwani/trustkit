import csv
import io

import pytest

from audit_helpers import NOW
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands._util import ctx
from trustkit.soa import annex_a_rows, generate_soa


def _mapped(c, req):
    return [cid for cid, rids in c.catalog.mappings["iso27001-2022"].items() if req in rids]


def test_rows_cover_all_93_annex_a_controls(c):
    from trustkit.status import compute
    # Make A.7.1 unmapped inside the test (the shipped catalog grows; don't pin it).
    for rids in c.catalog.mappings["iso27001-2022"].values():
        if "A.7.1" in rids:
            rids.remove("A.7.1")
    st = compute(c.catalog, c.program, c.store.entries(), now=NOW)
    rows = annex_a_rows(c.catalog, c.program, st)
    assert len(rows) == 93
    assert [r["control"] for r in rows][:2] == ["A.5.1", "A.5.2"]
    by = {r["control"]: r for r in rows}
    assert by["A.5.1"]["applicable"] == "Y"
    assert by["A.5.1"]["justification"] == "Implemented via " + ", ".join(sorted(_mapped(c, "A.5.1")))
    assert "POL-01" in by["A.5.1"]["justification"]
    assert by["A.7.1"]["justification"] == "Not yet assessed"
    assert by["A.7.1"]["status"] == "unmapped"
    assert "INC-01" in by["A.5.24"]["justification"] and "INC-96" in by["A.5.24"]["justification"]


def test_exclusion_only_when_every_mapped_control_excluded(edit_program, c):
    reason = "Handled entirely by the parent company platform"
    excl = [{"control": cid, "reason": reason} for cid in _mapped(c, "A.8.15")]
    c2 = edit_program(exclusions=excl)
    from trustkit.status import compute
    st = compute(c2.catalog, c2.program, c2.store.entries(), now=NOW)
    by = {r["control"]: r for r in annex_a_rows(c2.catalog, c2.program, st)}
    assert by["A.8.15"]["applicable"] == "N"
    assert by["A.8.15"]["justification"] == reason
    assert by["A.8.15"]["status"] == "excluded"
    # A.5.24 still has active controls -> applicable
    assert by["A.5.24"]["applicable"] == "Y"


def test_mixed_exclusion_keeps_applicable(edit_program):
    c = edit_program(exclusions=[{"control": "INC-96", "reason": "No incidents handled by this entity"}])
    from trustkit.status import compute
    st = compute(c.catalog, c.program, c.store.entries(), now=NOW)
    by = {r["control"]: r for r in annex_a_rows(c.catalog, c.program, st)}
    assert by["A.5.24"]["applicable"] == "Y"
    assert "INC-96" not in by["A.5.24"]["justification"] and "INC-01" in by["A.5.24"]["justification"]


def test_generate_writes_files_and_registers_evidence(c):
    out = generate_soa(c, now=NOW)
    md = c.dir / out["md"]
    cs = c.dir / out["csv"]
    assert md.parent.name == "reports" and cs.parent.name == "reports"
    text = md.read_text(encoding="utf-8")
    assert "not an audit opinion" in text and "compliant" not in text.lower().replace("not compliant", "")
    assert "| A.5.1 |" in text
    rows = list(csv.DictReader(io.StringIO(cs.read_text(encoding="utf-8"))))
    assert len(rows) == 93
    assert set(rows[0]) == {"control", "title", "applicable", "justification", "status"}
    entries = c.store.entries()
    spec_entries = [e for e in entries if e.get("spec") == "GOV-95.M1"]
    assert len(spec_entries) == 2
    assert spec_entries[-1]["path"].endswith(".md")
    assert c.store.verify() == []


def test_cli_soa(acme, capsys):
    assert main(["--no-git", "soa", acme]) == 0
    out = capsys.readouterr().out
    assert "soa-" in out
    d = client_dir(acme) / "reports"
    assert len(list(d.glob("soa-*.md"))) == 1 and len(list(d.glob("soa-*.csv"))) == 1


def test_requires_iso_in_scope(trust_home):
    main(["--no-git", "client", "init", "soc", "--name", "S", "--frameworks", "soc2-2017"])
    with pytest.raises(ValueError, match="iso27001-2022"):
        generate_soa(ctx("soc"), now=NOW)
    assert main(["--no-git", "soa", "soc"]) == 2
