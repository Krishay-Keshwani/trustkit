"""fw-regional: privacy, regulatory and regional frameworks."""
import re
from pathlib import Path

import pytest
import yaml

# framework id -> realistic minimum requirement count
MAPPED = {
    "gdpr-2016": 40,
    "dpdp-2023": 45,
    "ccpa-cpra": 45,
    "pipeda": 30,
    "eu-ai-act-2024": 40,
    "dora-2022": 25,
    "nis2-2022": 30,
    "cert-in-directions-2022": 10,
    "sebi-cscrf-2024": 25,
    "rbi-itgov-md-2023": 25,
}

DIGITISED = [
    "uk-gdpr-dpa2018", "singapore-pdpa", "au-privacy-act-apps", "au-essential-eight", "brazil-lgpd",
    "south-africa-popia", "japan-appi", "korea-pipa", "uae-pdpl", "saudi-pdpl", "china-pipl", "us-vcdpa",
    "us-cpa-colorado", "us-ctdpa", "nydfs-part-500", "glba-safeguards-rule", "sox-itgc", "iso22301-2019",
    "iso20000-1-2018", "uk-ncsc-caf", "bsi-c5-2020", "spain-ens", "hipaa-privacy", "hipaa-breach",
    "ftc-health-breach-rule", "swift-cscf", "rbi-cyber-security-framework-2016-banks", "irdai-cyber-guidelines-2023",
]

REGIONAL_FILES = sorted((Path(__file__).resolve().parents[1] / "catalog" / "controls").glob("regional-*.yaml"))


def test_catalog_still_valid(catalog):
    assert catalog.validate() == []


@pytest.mark.parametrize("fw,minimum", sorted(MAPPED.items()))
def test_mapped_framework(catalog, fw, minimum):
    f = catalog.frameworks[fw]
    assert len(f.requirements) >= minimum
    assert fw in catalog.mapped_frameworks()
    assert catalog.coverage_pct(fw) >= 80
    assert f.verified is False and "official text" in f.license_note and "Inclusion rule" in f.license_note
    assert f.category in {"privacy", "financial", "ai", "sector", "security"}
    assert f.jurisdiction != "global"


def test_at_least_25_digitised(catalog):
    present = [fw for fw in DIGITISED if fw in catalog.frameworks and fw in catalog.digitised_frameworks()]
    assert len(present) >= 25
    for fw in present:
        f = catalog.frameworks[fw]
        assert len(f.requirements) >= 8, fw
        assert f.verified is False and f.license_note


def test_regional_control_ids_in_range_and_mapped(catalog):
    assert REGIONAL_FILES
    ids = [d["id"] for p in REGIONAL_FILES for d in yaml.safe_load(p.read_text(encoding="utf-8"))]
    assert len(ids) == len(set(ids))
    mapped = {cid for m in catalog.mappings.values() for cid in m}
    for cid in ids:
        m = re.fullmatch(r"[A-Z]{3}-(\d{2})", cid)
        assert m and 50 <= int(m.group(1)) <= 89, cid
        assert cid in mapped, cid


@pytest.mark.parametrize("spec,max_days", [
    ("REG-50.M2", 90),   # CERT-In 6-hour reporting log
    ("PRV-68.M2", 90),   # DPDP Board intimation log
    ("REG-56.M2", 90),   # DORA major incident reporting log
    ("REG-57.M2", 90),   # NIS2 24h early warning log
])
def test_regulator_reporting_controls_have_manual_fresh_evidence(catalog, spec, max_days):
    s = catalog.evidence_spec(spec)
    assert s.kind == "manual" and s.freshness_days <= max_days


def test_regulator_clock_requirements_are_mapped(catalog):
    assert "REG-50" in catalog.coverage("cert-in-directions-2022")["CI-02"]
    assert "PRV-68" in catalog.coverage("dpdp-2023")["R.7(2)(b)"]
    assert "REG-56" in catalog.coverage("dora-2022")["Art.19(1)"]
    assert "REG-57" in catalog.coverage("nis2-2022")["Art.23(4)(a)"]
    assert "PRV-61" in catalog.coverage("gdpr-2016")["Art.33"]


def test_no_compliant_wording():
    root = Path(__file__).resolve().parents[1] / "catalog"
    files = REGIONAL_FILES + [root / "frameworks" / f"{fw}.yaml" for fw in [*MAPPED, *DIGITISED]]
    for p in files:
        assert not re.search(r"\bcompliant\b|\bcertified\b", p.read_text(encoding="utf-8"), re.I), p.name
