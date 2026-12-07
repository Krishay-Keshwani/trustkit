import csv
import io

import pytest

from audit_helpers import NOW
from trustkit.cli import main
from trustkit.client import client_dir
from trustkit.commands._util import ctx
from trustkit.soa import annex_a_rows, generate_soa


def test_rows_cover_all_93_annex_a_controls(c):
    from trustkit.status import compute
    st = compute(c.catalog, c.program, c.store.entries(), now=NOW)
    rows = annex_a_rows(c.catalog, c.program, st)
    assert len(rows) == 93
    assert [r["control"] for r in rows][:2] == ["A.5.1", "A.5.2"]
    by = {r["control"]: r for r in rows}
    assert by["A.5.1"]["applicable"] == "Y"
    assert by["A.5.1"]["justification"] == "Implemented via POL-01"
    assert by["A.5.1"]["status"] == "no-evidence"
    assert by["A.7.1"]["justification"] == "Not yet assessed"
    assert by["A.7.1"]["status"] == "unmapped"
    assert by["A.5.24"]["justification"] == "Implemented via INC-01, INC-96"


def test_exclusion_only_when_every_mapped_control_excluded(edit_program):
    c = edit_program(exclusions=[
        {"control": "LOG-01", "reason": "Logging handled by the parent company platform"},
        {"control": "CRY-01", "reason": "No cryptographic key management in scope"},
        {"control": "NET-01", "reason": "Network handled entirely by hosting provider"}])
    from trustkit.status import compute
    st = compute(c.catalog, c.program, c.store.entries(), now=NOW)
    by = {r["control"]: r for r in annex_a_rows(c.catalog, c.program, st)}
    assert by["A.8.15"]["applicable"] == "N"             # LOG-01 only
    assert by["A.8.15"]["justification"] == "Logging handled by the parent company platform"
    assert by["A.8.15"]["status"] == "excluded"
    assert by["A.8.20"]["applicable"] == "N"
    # A.8.3 maps to NET-01 only; A.8.24 CRY-01 only; A.5.24 has INC-01 active -> still applicable
    assert by["A.5.24"]["applicable"] == "Y"
    # mixed: A.5.15 maps to IAM-02 only; check a requirement with one of two controls excluded
    assert by["A.8.16"]["applicable"] == "Y"


def test_mixed_exclusion_keeps_applicable(edit_program):
    c = edit_program(exclusions=[{"control": "INC-96", "reason": "No incidents handled by this entity"}])
    from trustkit.status import compute
    st = compute(c.catalog, c.program, c.store.entries(), now=NOW)
    by = {r["control"]: r for r in annex_a_rows(c.catalog, c.program, st)}
    assert by["A.5.24"]["applicable"] == "Y"
    assert by["A.5.24"]["justification"] == "Implemented via INC-01"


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
