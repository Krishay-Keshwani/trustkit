from trustkit.catalog import Catalog
from trustkit.cli import main


def test_show_control_lists_requirements_from_every_mapping_file(capsys):
    assert main(["catalog", "show", "BCK-01", "--framework", "soc2-2017"]) == 0
    out = capsys.readouterr().out
    expected = sorted(rid for rid in Catalog().mappings["soc2-2017"]["BCK-01"])
    assert "PI1.5" in expected and "A1.2" in expected                      # PI1.5 lives in soc2-2017--security.yaml
    line = [l for l in out.splitlines() if l.startswith("soc2-2017")][0]
    assert line.split(":", 1)[1].split() == expected


def test_show_control_all_frameworks_and_specs(capsys):
    assert main(["catalog", "show", "IAM-01"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("IAM-01 ")
    assert any(s.id in out for s in Catalog().controls["IAM-01"].evidence)
    assert "iso27001-2022:" in out and "soc2-2017:" in out


def test_show_requirement_lists_controls(capsys):
    assert main(["catalog", "show", "A.8.15", "--framework", "iso27001-2022"]) == 0
    out = capsys.readouterr().out
    want = sorted(Catalog().coverage("iso27001-2022")["A.8.15"])
    assert want and out.strip().splitlines()[-1].split(":", 1)[1].split() == want


def test_show_unknown(capsys):
    assert main(["catalog", "show", "NOPE-99"]) == 2
    assert main(["catalog", "show", "Z.9", "--framework", "iso27001-2022"]) == 2
    assert main(["catalog", "show", "A.8.15"]) == 2                        # requirement needs --framework
