"""Generate evals/golden.yaml from the CURRENT catalog (expected IDs are derived, never typed by hand).

    uv run python tools/gen_golden.py            # writes evals/golden.yaml
Re-run after the catalog changes; tests only require every recorded expected ID to still be derivable.
"""
from pathlib import Path

import yaml

from trustkit.catalog import Catalog
from trustkit.evals import derive

# (kind, args, question). Several controls can map to one requirement and the catalog keeps growing, so
# controls_for_req questions are accept-any-of (match: any); the other kinds are exact sets (match: all).
SPEC = [
    ("controls_for_req", {"framework": "iso27001-2022", "requirement": "A.8.15"}, "Which control evidences ISO/IEC 27001:2022 Annex A control A.8.15 (framework id iso27001-2022)?"),
    ("controls_for_req", {"framework": "iso27001-2022", "requirement": "A.8.24"}, "Which control evidences ISO/IEC 27001:2022 Annex A control A.8.24 (framework id iso27001-2022)?"),
    ("controls_for_req", {"framework": "iso27001-2022", "requirement": "A.8.13"}, "Which control evidences ISO/IEC 27001:2022 Annex A control A.8.13 (framework id iso27001-2022)?"),
    ("controls_for_req", {"framework": "iso27001-2022", "requirement": "A.6.1"}, "Which control evidences ISO/IEC 27001:2022 Annex A control A.6.1 (framework id iso27001-2022)?"),
    ("controls_for_req", {"framework": "soc2-2017", "requirement": "CC6.6"}, "Which control evidences SOC 2 criterion CC6.6 (framework id soc2-2017)?"),
    ("controls_for_req", {"framework": "soc2-2017", "requirement": "CC7.3"}, "Which control evidences SOC 2 criterion CC7.3 (framework id soc2-2017)?"),
    ("controls_for_req", {"framework": "soc2-2017", "requirement": "CC9.2"}, "Which control evidences SOC 2 criterion CC9.2 (framework id soc2-2017)?"),
    ("controls_for_req", {"framework": "soc2-2017", "requirement": "CC6.1"}, "Which controls evidence SOC 2 criterion CC6.1 (framework id soc2-2017)?"),
    ("controls_for_req", {"framework": "soc2-2017", "requirement": "CC7.2"}, "Which controls evidence SOC 2 criterion CC7.2 (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "soc2-2017", "control": "CHG-01"}, "Which SOC 2 criteria does CHG-01 map to (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "soc2-2017", "control": "BCK-01"}, "Which SOC 2 criteria does BCK-01 map to (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "soc2-2017", "control": "INC-01"}, "Which SOC 2 criteria does INC-01 map to (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "soc2-2017", "control": "POL-01"}, "Which SOC 2 criteria does POL-01 map to (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "soc2-2017", "control": "END-01"}, "Which SOC 2 criteria does END-01 map to (framework id soc2-2017)?"),
    ("reqs_for_control", {"framework": "iso27001-2022", "control": "IAM-02"}, "Which ISO/IEC 27001:2022 Annex A controls does IAM-02 map to (framework id iso27001-2022)?"),
    ("reqs_for_control", {"framework": "iso27001-2022", "control": "MON-01"}, "Which ISO/IEC 27001:2022 Annex A controls does MON-01 map to (framework id iso27001-2022)?"),
    ("reqs_for_control", {"framework": "iso27001-2022", "control": "VEN-01"}, "Which ISO/IEC 27001:2022 Annex A controls does VEN-01 map to (framework id iso27001-2022)?"),
    ("spec_for_check", {"check": "aws.cloudtrail.multi_region"}, "Which evidence spec ID is produced by the automated check aws.cloudtrail.multi_region?"),
    ("spec_for_check", {"check": "github.org.2fa_required"}, "Which evidence spec ID is produced by the automated check github.org.2fa_required?"),
    ("spec_for_check", {"check": "aws.iam.root_mfa"}, "Which evidence spec ID is produced by the automated check aws.iam.root_mfa?"),
    ("spec_for_check", {"check": "github.repo.review_required"}, "Which evidence spec ID is produced by the automated check github.repo.review_required?"),
    ("specs_of_control", {"control": "IAM-01"}, "List every evidence spec ID of control IAM-01."),
    ("control_by_title", {"title": "Access approved and reviewed quarterly"}, "Which control ID is titled 'Access approved and reviewed quarterly'?"),
    ("control_by_title", {"title": "Privileged access restricted"}, "Which control ID is titled 'Privileged access restricted'?"),
    ("control_by_title", {"title": "Background screening"}, "Which control ID is titled 'Background screening'?"),
]


def build(catalog: Catalog) -> list[dict]:
    out = []
    for n, (kind, args, question) in enumerate(SPEC, start=1):
        expected = derive(catalog, kind, args)
        if not expected:
            raise SystemExit(f"Q{n:02d}: nothing derived for {kind} {args}")
        q = {"id": f"Q{n:02d}", "kind": kind, "args": args, "question": question, "expected": expected}
        if kind == "controls_for_req":
            q["match"] = "any"
        out.append(q)
    return out


if __name__ == "__main__":
    qs = build(Catalog())
    path = Path(__file__).resolve().parents[1] / "evals" / "golden.yaml"
    header = ("# Golden questions for the grc agent. Expected IDs are derived from the catalog by tools/gen_golden.py.\n"
              "# Run: uv run python tools/run_evals.py   (live; needs `hermes -p grc`)  |  --dry-run --answers FILE (offline)\n")
    path.write_text(header + yaml.safe_dump({"questions": qs}, sort_keys=False, allow_unicode=True, width=200), encoding="utf-8")
    print(f"{len(qs)} questions -> {path}")
