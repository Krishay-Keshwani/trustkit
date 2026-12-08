def test_shipped_catalog_is_valid(catalog):
    assert catalog.validate() == []


def test_counts(catalog):
    assert len(catalog.frameworks["soc2-2017"].requirements) == 61
    assert len(catalog.frameworks["iso27001-2022"].requirements) == 118
    assert len(catalog.controls) >= 19          # other catalog streams add controls
    assert len(catalog.checks) == 9


def test_bad_mapping_reported(catalog):
    catalog.mappings["soc2-2017"]["IAM-01"].append("CC99.9")
    assert any("CC99.9" in e for e in catalog.validate())


def test_unknown_check_reported(catalog):
    catalog.controls["IAM-01"].evidence[0].check = "nope"
    assert any("unknown check nope" in e for e in catalog.validate())


def test_unmapped_control_reported(catalog):
    for fw in catalog.mappings.values():
        fw.pop("GOV-01", None)
    assert any("GOV-01: not mapped" in e for e in catalog.validate())


def test_coverage(catalog):
    cov = catalog.coverage("iso27001-2022")
    assert "IAM-01" in cov["A.8.5"]
    catalog.mappings["iso27001-2022"] = {}
    assert catalog.coverage("iso27001-2022")["A.7.1"] == []


def test_evidence_spec_lookup(catalog):
    assert catalog.evidence_spec("POL-01.M1").kind == "manual"


def test_mapping_fragments_merge(tmp_path):
    import shutil
    from pathlib import Path
    from trustkit.catalog import Catalog
    src = Path(__file__).resolve().parents[1] / "catalog"
    shutil.copytree(src, tmp_path / "catalog")
    (tmp_path / "catalog" / "mappings" / "soc2-2017--extra.yaml").write_text(
        "framework: soc2-2017\nmap:\n  IAM-01: [CC6.2]\n  LOG-01: [CC7.2]\n", encoding="utf-8")
    cat = Catalog(tmp_path / "catalog")
    assert cat.mappings["soc2-2017"]["IAM-01"] == ["CC6.1", "CC6.2"]
    assert cat.mappings["soc2-2017"]["LOG-01"] == ["CC7.2"]
    assert cat.validate() == []
