from datetime import datetime, timezone

from trustkit.models import Program
from trustkit.reports import framework_matrix_md
from trustkit.status import compute

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_matrix(catalog):
    prog = Program.model_validate({"slug": "a", "name": "Acme", "frameworks": ["iso27001-2022"]})
    for rids in catalog.mappings["iso27001-2022"].values():   # make A.7.1 unmapped regardless of catalog growth
        if "A.7.1" in rids:
            rids.remove("A.7.1")
    st = compute(catalog, prog, [], now=NOW)
    md = framework_matrix_md(catalog, prog, st, "iso27001-2022", "abc123")
    assert md.startswith("# ISO/IEC 27001:2022: readiness for Acme")
    assert "| A.5.1 | Policies for information security | POL-01 | no-evidence |" in md
    assert "| A.7.1 | Physical security perimeters | - | unmapped |" in md
    assert "`abc123`" in md and "not an audit opinion" in md
