"""fw-security stream: framework presence, size and mapping coverage."""
import re

import pytest

# framework id -> minimum number of requirements
ADDED = {
    "iso27701-2019": 80,
    "iso27017-2015": 40,
    "iso27018-2019": 25,
    "iso42001-2023": 60,
    "iso9001-2015": 50,
    "nist-csf-2.0": 106,
    "nist-800-53-r5-moderate": 170,
    "fedramp-moderate-r5": 170,
    "nist-800-171-r2": 110,
    "cmmc-l2-v2": 110,
    "cis-v8": 153,
    "csa-ccm-v4": 197,
    "pci-dss-4.0.1": 63,
    "hipaa-security": 60,
    "cyber-essentials-2025": 25,
    "tisax-vda-isa-6": 40,
}
SECURITY_PREFIXES = ("GOV", "POL", "RSK", "CMP", "IAM", "DAT", "CRY", "AST", "OPS", "LOG", "MON", "VUL", "NET",
                     "END", "SDL", "HR", "PHY", "BCM", "INC", "VEN", "CLD", "PRV", "AIM", "QMS")


@pytest.mark.parametrize("fw,minimum", sorted(ADDED.items()))
def test_added_framework_present_and_mapped(catalog, fw, minimum):
    f = catalog.frameworks[fw]
    assert len(f.requirements) >= minimum
    assert f.verified is False
    assert "official" in f.license_note.lower()
    assert catalog.coverage_pct(fw) >= 80


@pytest.mark.parametrize("fw", ["soc2-2017", "iso27001-2022"])
def test_soc2_iso_coverage(catalog, fw):
    assert catalog.coverage_pct(fw) >= 90


def test_exact_counts_for_enumerated_frameworks(catalog):
    assert len(catalog.frameworks["nist-800-171-r2"].requirements) == 110
    assert len(catalog.frameworks["cmmc-l2-v2"].requirements) == 110
    assert len(catalog.frameworks["nist-csf-2.0"].requirements) == 106
    assert len(catalog.frameworks["cis-v8"].requirements) == 153
    assert len(catalog.frameworks["csa-ccm-v4"].requirements) == 197


def test_hipaa_marks_required_or_addressable(catalog):
    for rid, title in catalog.frameworks["hipaa-security"].requirements.items():
        assert title.startswith("Standard:") or re.search(r"\((R|A)\)$", title), rid


def test_security_controls_use_reserved_id_range(catalog):
    from pathlib import Path
    import yaml
    files = sorted((Path(catalog.root) / "controls").glob("security-*.yaml"))
    assert files
    for f in files:
        for c in yaml.safe_load(f.read_text(encoding="utf-8")):
            prefix, num = c["id"].split("-")
            assert prefix in SECURITY_PREFIXES and 10 <= int(num) <= 49, c["id"]


def test_physical_controls_inherited_from_cloud_provider(catalog):
    cov = catalog.coverage("iso27001-2022")
    for rid in ("A.7.1", "A.7.2", "A.7.11"):
        assert "PHY-10" in cov[rid]
