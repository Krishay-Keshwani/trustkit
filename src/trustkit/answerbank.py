"""Answer bank: statements we can stand behind, each with its basis and citations.

Sources
- control: an in-scope control. Only status `pass` produces an assertive statement; any other status
  yields an "in progress" entry that is flagged and never used as an answer.
- policy:  an approved policy (`policies/*.md`, front matter `approved_at` not null), one entry per section.
- kb:      a snippet from the knowledge hub, always an *attributed quotation* of the client's own
  published text, cited with its source.

Nothing is generated: every statement is catalog text, policy text or kb text.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import yaml

from .kb import read_snippets
from .retrieval import Index
from .status import compute

BACKED = {"pass", "approved"}                  # may be asserted
ATTRIBUTED = {"attributed"}                    # kb quotation: cited, never asserted as our own claim
DEFAULT_THRESHOLD = 0.30
MAX_STATEMENT = 600


def bank_path(client_dir: Path) -> Path:
    return Path(client_dir) / "kb" / "answer-bank.json"


# ---------------------------------------------------------------------------------- policies
_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)(.*)\Z", re.S)


def parse_policy(text: str) -> tuple[dict, str]:
    m = _FM.match(text.replace("\r\n", "\n"))
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    return (fm if isinstance(fm, dict) else {}), m.group(2)


def _sections(body: str) -> list[tuple[str, str]]:
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in body.splitlines():
        m = re.match(r"^#{1,4}\s+(.*)", line)
        if m:
            out.append((m.group(1).strip(), []))
        else:
            out[-1][1].append(line)
    return [(h, re.sub(r"\s+", " ", " ".join(ls)).strip()) for h, ls in out]


def approved_policies(client_dir: Path) -> list[dict]:
    """Approved policies only: {id, title, approved_at, version, controls, sections: [(heading, text)]}."""
    pdir = Path(client_dir) / "policies"
    found = []
    for f in sorted(pdir.glob("*.md")) if pdir.exists() else []:
        fm, body = parse_policy(f.read_text(encoding="utf-8"))
        if not fm.get("approved_at"):
            continue
        pid = str(fm.get("id") or f.stem)
        controls = fm.get("controls") or []
        found.append({"id": pid, "title": str(fm.get("title") or pid), "approved_at": str(fm["approved_at"]),
                      "version": str(fm.get("version") or ""), "file": f.name,
                      "controls": [str(c) for c in controls] if isinstance(controls, list) else [],
                      "sections": [(h, t) for h, t in _sections(body) if len(t) >= 40]})
    return found


# ---------------------------------------------------------------------------------- build
def _clip(s: str, n: int = MAX_STATEMENT) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: s.rfind(" ", 0, n)].rstrip(",;: ") + " ..."


def build_bank(c, now: datetime | None = None) -> list[dict]:
    """`c` is a `_util.Ctx`. Deterministic for fixed inputs."""
    st = compute(c.catalog, c.program, c.store.entries(), now)
    fw_titles = {fw: c.catalog.frameworks[fw].requirements for fw in c.program.frameworks}
    entries: list[dict] = []
    for ctl in sorted(c.catalog.controls_for(c.program.frameworks), key=lambda x: x.id):
        cs = st["controls"][ctl.id]
        if cs["status"] == "excluded":
            continue
        evid = sorted({s["evidence"] for s in cs["specs"].values() if s["evidence"]})
        reqs = [f"{fw} {rid}" for fw in c.program.frameworks
                for rid, r in st["frameworks"][fw]["requirements"].items() if ctl.id in r["controls"]]
        words = [ctl.domain] + [s.description for s in ctl.evidence] + \
                [fw_titles[fw][rid.split(" ", 1)[1]] for fw in c.program.frameworks
                 for rid in [r for r in reqs if r.startswith(fw + " ")]]
        if cs["status"] == "pass":
            statement = ctl.statement
            cite = f"control {ctl.id} (pass)" + (f"; evidence {', '.join(evid)}" if evid else "")
        else:
            statement = (f"IN PROGRESS, not asserted: {ctl.title} is not yet evidenced "
                         f"(current status: {cs['status']}). Intended statement: {ctl.statement}")
            cite = f"control {ctl.id} ({cs['status']})"
        entries.append({"id": f"AB-CTL-{ctl.id}", "topic": ctl.title, "statement": statement, "controls": [ctl.id],
                        "evidence_ids": evid, "status": cs["status"], "source": "control", "citation": cite,
                        "policy_ids": [], "sources": [], "assertive": cs["status"] == "pass",
                        "keywords": " ".join(words), "requirements": reqs})
    for pol in approved_policies(c.dir):
        for n, (heading, text) in enumerate(pol["sections"], start=1):
            topic = f"{pol['title']}: {heading}" if heading else pol["title"]
            entries.append({"id": f"AB-POL-{pol['id']}-{n:02d}", "topic": topic, "statement": _clip(text),
                            "controls": pol["controls"], "evidence_ids": [], "status": "approved", "source": "policy",
                            "citation": f"policy {pol['id']} v{pol['version'] or '?'} approved {pol['approved_at']}",
                            "policy_ids": [pol["id"]], "sources": [], "assertive": True, "keywords": heading,
                            "requirements": []})
    for sn in read_snippets(c.dir):
        entries.append({"id": f"AB-{sn['id']}", "topic": sn["title"], "statement": _clip(sn["text"]), "controls": [],
                        "evidence_ids": [sn["evidence_id"]] if sn.get("evidence_id") else [], "status": "attributed",
                        "source": "kb", "citation": f"published source {sn['source']}", "policy_ids": [],
                        "sources": [sn["source"]], "assertive": False, "keywords": "", "requirements": []})
    return entries


def write_bank(c, now: datetime | None = None) -> tuple[Path, list[dict]]:
    entries = build_bank(c, now)
    p = bank_path(c.dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"client": c.slug, "entries": entries}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p, entries


def load_bank(client_dir: Path) -> list[dict]:
    p = bank_path(client_dir)
    if not p.exists():
        raise FileNotFoundError(f"no answer bank at {p} (run 'trust answers build <slug>')")
    return json.loads(p.read_text(encoding="utf-8"))["entries"]


# ---------------------------------------------------------------------------------- retrieval
class Bank:
    def __init__(self, entries: list[dict]):
        self.entries = entries
        self.index = Index([[(e["topic"], 3.0), (e["statement"], 1.0), (e.get("keywords", ""), 1.5)] for e in entries])

    def answer(self, question: str, threshold: float = DEFAULT_THRESHOLD, max_entries: int = 3) -> dict:
        """Result keys: outcome (answered|attributed|needs_human), answer, confidence, entries, citations, lead."""
        hits = self.index.search(question, k=8)
        if not hits or hits[0][1] < threshold or not hits[0][2]:
            lead = self._lead(hits)
            return self._needs_human("no sufficiently close backed topic in the answer bank", lead, hits)
        top_i, top_s, _ = hits[0]
        top = self.entries[top_i]
        if top["status"] not in BACKED | ATTRIBUTED:
            return self._needs_human(f"best match {top['id']} is {top['status']}, not evidenced", self._lead(hits), hits)
        want = BACKED if top["status"] in BACKED else ATTRIBUTED
        chosen = [(i, s) for i, s, shared in hits
                  if self.entries[i]["status"] in want and s >= max(threshold, 0.85 * top_s) and shared][:max_entries]
        picked = [self.entries[i] for i, _ in chosen]
        citations = _citations(picked)
        if top["status"] in BACKED:
            text = " ".join(e["statement"] for e in picked)
            outcome = "answered"
        else:
            e = picked[0]
            text = f"Per our published material ({e['sources'][0]}): {e['statement']}"
            outcome = "attributed"
        return {"outcome": outcome, "answer": text, "confidence": round(min(1.0, top_s), 2), "entries": [e["id"] for e in picked],
                "citations": citations, "lead": None}

    def _lead(self, hits) -> str | None:
        for i, s, shared in hits:
            if shared and s > 0.08:
                e = self.entries[i]
                tag = e["status"] if e["status"] not in BACKED else "low match"
                return f"{e['topic']} [{e['id']}, {tag}]"
        return None

    def _needs_human(self, why: str, lead: str | None, hits) -> dict:
        best = round(hits[0][1], 2) if hits else 0.0
        text = f"NEEDS HUMAN: {lead}" if lead else "NEEDS HUMAN: no related control, policy or source found"
        return {"outcome": "needs_human", "answer": text, "confidence": min(best, 0.29), "entries": [],
                "citations": {"controls": [], "evidence_ids": [], "policy_ids": [], "sources": []}, "lead": lead, "reason": why}


def _citations(entries: list[dict]) -> dict[str, list[str]]:
    return {"controls": sorted({c for e in entries for c in e["controls"]}),
            "evidence_ids": sorted({x for e in entries for x in e["evidence_ids"]}),
            "policy_ids": sorted({p for e in entries for p in e["policy_ids"]}),
            "sources": sorted({s for e in entries for s in e["sources"]})}


def citation_text(cit: dict[str, list[str]]) -> str:
    parts = []
    if cit["controls"]:
        parts.append("controls: " + ", ".join(cit["controls"]))
    if cit["evidence_ids"]:
        parts.append("evidence: " + ", ".join(cit["evidence_ids"]))
    if cit["policy_ids"]:
        parts.append("policies: " + ", ".join(cit["policy_ids"]))
    if cit["sources"]:
        parts.append("sources: " + ", ".join(cit["sources"]))
    return "; ".join(parts)
