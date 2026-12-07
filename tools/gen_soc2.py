"""One-off: build catalog/frameworks/soc2-2017.yaml from the soc2 skill's tsc-criteria.md."""
import re
import sys
from pathlib import Path

import yaml

src = Path(sys.argv[1]).read_text(encoding="utf-8")
reqs = {m.group(1): m.group(2).strip()
        for m in re.finditer(r"^- ((?:CC|A|C|PI|P)\d+\.\d+) (.+)$", src, re.M)}
doc = {
    "id": "soc2-2017",
    "name": "SOC 2 Trust Services Criteria",
    "version": "2017 TSC (2022 revised points of focus)",
    "source_url": "https://www.aicpa-cima.com/resources/download/2017-trust-services-criteria-with-revised-points-of-focus-2022",
    "license_note": "Criterion IDs with short titles only; full criteria text is AICPA copyright.",
    "requirements": reqs,
}
Path(sys.argv[2]).write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
print(len(reqs))
