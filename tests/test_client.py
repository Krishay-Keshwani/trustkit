import pytest

from trustkit.client import init_client, load_program


def test_init_layout(trust_home, catalog):
    d = init_client("acme-health", "Acme Health", ["soc2-2017", "iso27001-2022"], catalog, run_git=False)
    assert (d / "program.yaml").exists() and (d / "engagement.md").exists()
    assert (d / "evidence" / "files").is_dir() and (d / "status").is_dir()
    assert "Acme Health" in (d / "engagement.md").read_text(encoding="utf-8")
    assert load_program("acme-health").frameworks == ["soc2-2017", "iso27001-2022"]


def test_evidence_bytes_protected_from_eol_conversion(trust_home, catalog):
    d = init_client("acme", "Acme", ["soc2-2017"], catalog, run_git=False)
    assert (d / ".gitattributes").read_text(encoding="utf-8").strip() == "* -text"


def test_bad_slug(trust_home, catalog):
    with pytest.raises(ValueError):
        init_client("Acme_Health", "x", ["soc2-2017"], catalog, run_git=False)


def test_unknown_framework(trust_home, catalog):
    with pytest.raises(ValueError, match="unknown framework"):
        init_client("acme", "Acme", ["sox"], catalog, run_git=False)


def test_no_overwrite(trust_home, catalog):
    init_client("acme", "Acme", ["soc2-2017"], catalog, run_git=False)
    with pytest.raises(FileExistsError):
        init_client("acme", "Acme", ["soc2-2017"], catalog, run_git=False)


def test_unknown_client(trust_home):
    with pytest.raises(FileNotFoundError, match="unknown client"):
        load_program("ghost")
