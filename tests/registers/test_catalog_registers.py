"""The register controls (ids 90-94 namespace) exist, are mapped and validate."""


def test_register_controls_exist(catalog):
    for cid, spec in [("PRV-90", "PRV-90.M1"), ("PRV-91", "PRV-91.M1"), ("PRV-92", "PRV-92.M1"),
                      ("AST-93", "AST-93.M1")]:
        assert cid in catalog.controls
        assert catalog.evidence_spec(spec).kind == "manual"


def test_register_mappings(catalog):
    soc2, iso = catalog.mappings["soc2-2017"], catalog.mappings["iso27001-2022"]
    assert "P1.1" in soc2["PRV-90"] and "A.5.34" in iso["PRV-90"]
    assert "A.5.34" in iso["PRV-91"] and "A.5.34" in iso["PRV-92"]
    assert {"P5.1", "P5.2", "P8.1"} <= set(soc2["PRV-92"])
    assert "CC6.1" in soc2["AST-93"] and "A.5.9" in iso["AST-93"]
    # the base mappings are untouched
    assert soc2["POL-01"] == ["CC1.1", "CC2.2", "CC5.3"]


def test_catalog_still_valid(catalog):
    assert catalog.validate() == []
