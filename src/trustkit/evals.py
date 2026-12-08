"""Agent evals: golden questions with expected catalog IDs, scored for recall and hallucinated IDs.

Live mode asks the Hermes `grc` profile each question (`hermes -p grc chat -q ...`); dry-run mode scores a
recorded answers file, so tests and `trust parity` never call a model. Golden questions only contain catalog
facts (no client data), so nothing client-specific is sent anywhere.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

import yaml

from .catalog import Catalog

MIN_RECALL = 0.85
SUFFIX = " answer with IDs only"
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
DEFAULT_GOLDEN = Path(__file__).resolve().parents[2] / "evals" / "golden.yaml"


# ---------------------------------------------------------------------------------- ID universe and extraction
def known_ids(catalog: Catalog) -> set[str]:
    ids = set(catalog.controls) | set(catalog.checks) | set(catalog.sqlchecks) | set(catalog.frameworks)
    ids |= {s.id for c in catalog.controls.values() for s in c.evidence}
    ids |= {rid for f in catalog.frameworks.values() for rid in f.requirements}
    return ids


def _norm(token: str) -> str:
    return token.upper()


def _shape(rid: str) -> str | None:
    if not re.search(r"[A-Za-z]", rid):
        return None                                       # numeric clauses: counted when known, never "hallucinated"
    return re.sub(r"\d+", "<n>", re.escape(rid)).replace("<n>", r"\d+")


def id_pattern(catalog: Catalog) -> re.Pattern:
    prefixes = sorted({c.split("-")[0] for c in catalog.controls}, key=len, reverse=True)
    shapes = {s for f in catalog.frameworks.values() for rid in f.requirements if (s := _shape(rid))}
    parts = [rf"(?:{'|'.join(map(re.escape, prefixes))})-\d{{2,3}}(?:\.[AM]\d+)?"] if prefixes else []
    parts += sorted(shapes, key=len, reverse=True)
    numeric = r"\d+(?:\.\d+)+"
    return re.compile(r"(?<![\w.\-])(?<!TLS )(?<!SSL )(?<!TLSv)(?<!HTTP/)(?:" + "|".join(parts + [numeric]) + r")(?!\.?[\w\-])", re.I)


def extract_ids(text: str, catalog: Catalog, pattern: re.Pattern | None = None, known: set[str] | None = None) -> tuple[list[str], list[str]]:
    """Return (found catalog IDs, hallucinated ID-shaped tokens), each unique and in order of appearance."""
    pattern = pattern or id_pattern(catalog)
    known = known or {_norm(i) for i in known_ids(catalog)}
    found: list[str] = []
    bad: list[str] = []
    for m in pattern.finditer(text):
        tok = _norm(m.group(0))
        if tok in known:
            if tok not in found:
                found.append(tok)
        elif re.search(r"[A-Z]", tok) and tok not in bad:      # shaped like a catalog ID, but not one
            bad.append(tok)
    return found, bad


# ---------------------------------------------------------------------------------- golden file
def load_golden(path: Path | None = None) -> list[dict]:
    data = yaml.safe_load(Path(path or DEFAULT_GOLDEN).read_text(encoding="utf-8"))
    qs = data["questions"] if isinstance(data, dict) else data
    ids = [q["id"] for q in qs]
    if len(ids) != len(set(ids)):
        raise ValueError("golden: duplicate question ids")
    for q in qs:
        if not q.get("question") or not q.get("expected"):
            raise ValueError(f"golden {q.get('id')}: question and expected are required")
        if q.get("match", "all") not in ("all", "any"):
            raise ValueError(f"golden {q.get('id')}: match must be 'all' or 'any'")
    return qs


def derive(catalog: Catalog, kind: str, args: dict) -> list[str]:
    """Recompute the expected IDs for a question from the current catalog (used to keep golden.yaml honest)."""
    if kind == "controls_for_req":
        return sorted(c for c, reqs in catalog.mappings.get(args["framework"], {}).items() if args["requirement"] in reqs)
    if kind == "reqs_for_control":
        return sorted(catalog.mappings.get(args["framework"], {}).get(args["control"], []))
    if kind == "spec_for_check":
        return sorted(s.id for c in catalog.controls.values() for s in c.evidence if s.check == args["check"])
    if kind == "specs_of_control":
        return sorted(s.id for s in catalog.controls[args["control"]].evidence)
    if kind == "controls_in_domain":
        return sorted(c.id for c in catalog.controls.values() if c.domain == args["domain"])
    if kind == "control_by_title":
        return sorted(c.id for c in catalog.controls.values() if c.title == args["title"])
    raise ValueError(f"unknown golden kind {kind!r}")


# ---------------------------------------------------------------------------------- scoring
def score(golden: list[dict], answers: dict[str, str], catalog: Catalog, min_recall: float = MIN_RECALL,
          max_hallucinated: int = 0) -> dict:
    pat = id_pattern(catalog)
    known = {_norm(i) for i in known_ids(catalog)}
    per, recalls, halluc = [], [], []
    for q in golden:
        text = answers.get(q["id"])
        found, bad = extract_ids(text or "", catalog, pat, known)
        expected = [_norm(e) for e in q["expected"]]
        hit = [e for e in expected if e in found]
        # match "any": several controls legitimately map, so naming any one accepted ID is a full-credit answer
        r = float(bool(hit)) if q.get("match", "all") == "any" else len(hit) / len(expected)
        recalls.append(r)
        halluc += [(q["id"], b) for b in bad]
        per.append({"id": q["id"], "answered": text is not None, "recall": round(r, 3), "expected": expected,
                    "found": found, "missed": [] if r == 1.0 else [e for e in expected if e not in found], "hallucinated": bad})
    recall = round(sum(recalls) / len(recalls), 3) if recalls else 0.0
    unique_bad = sorted({b for _, b in halluc})
    ok = bool(golden) and recall >= min_recall and len(unique_bad) <= max_hallucinated
    return {"verdict": "PASS" if ok else "FAIL", "recall": recall, "min_recall": min_recall, "questions": len(golden),
            "hallucinated": unique_bad, "hallucinated_in": [f"{q}:{b}" for q, b in halluc], "per_question": per}


# ---------------------------------------------------------------------------------- live run
def run_live(golden: list[dict], *, profile: str = "grc", timeout: int = 180, run: Callable = subprocess.run,
             on_answer: Callable[[str, str], None] | None = None) -> dict[str, str]:
    exe = shutil.which("hermes") or "hermes"
    answers: dict[str, str] = {}
    for q in golden:
        try:
            r = run([exe, "-p", profile, "chat", "-q", q["question"].rstrip() + SUFFIX, "-Q"], capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
            # -Q prints only the final answer; strip any terminal colour codes so IDs are not glued to them.
            answers[q["id"]] = ANSI.sub("", r.stdout) if r.returncode == 0 else ""
        except subprocess.TimeoutExpired:
            answers[q["id"]] = ""                      # a timeout is a miss, never a pass
        if on_answer:
            on_answer(q["id"], answers[q["id"]])
    return answers


def load_answers(path: Path) -> dict[str, str]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))      # JSON is valid YAML
    if isinstance(data, dict) and "answers" in data:
        data = data["answers"]
    if not isinstance(data, dict):
        raise ValueError("answers file must map question id -> answer text")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def main(argv: list[str] | None = None, catalog: Catalog | None = None, run: Callable = subprocess.run) -> int:
    ap = argparse.ArgumentParser(description="Score the grc agent against evals/golden.yaml")
    ap.add_argument("--golden", default=str(DEFAULT_GOLDEN))
    ap.add_argument("--dry-run", action="store_true", help="do not call the agent; score --answers instead")
    ap.add_argument("--answers", help="answers file (JSON/YAML mapping question id -> answer) for --dry-run")
    ap.add_argument("--record", help="live mode: also write the raw answers to this JSON file")
    ap.add_argument("--profile", default="grc")
    ap.add_argument("--timeout", type=int, default=180, help="seconds per question (live)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-recall", type=float, default=MIN_RECALL)
    ap.add_argument("--max-hallucinated", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        golden = load_golden(Path(a.golden))
        if a.limit:
            golden = golden[: a.limit]
        catalog = catalog or Catalog()
        if a.dry_run:
            if not a.answers:
                raise ValueError("--dry-run needs --answers <file>")
            answers = load_answers(Path(a.answers))
        else:
            answers = run_live(golden, profile=a.profile, timeout=a.timeout, run=run)
            if a.record:
                Path(a.record).parent.mkdir(parents=True, exist_ok=True)
                Path(a.record).write_text(json.dumps(answers, indent=2, ensure_ascii=False), encoding="utf-8")
    except (ValueError, FileNotFoundError, KeyError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    res = score(golden, answers, catalog, a.min_recall, a.max_hallucinated)
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        for p in res["per_question"]:
            flag = "ok  " if not p["missed"] and not p["hallucinated"] else "MISS"
            extra = (f" missed={','.join(p['missed'])}" if p["missed"] else "") + (f" hallucinated={','.join(p['hallucinated'])}" if p["hallucinated"] else "")
            print(f"{flag} {p['id']:8} recall={p['recall']:.2f}{extra}")
        print(f"{res['verdict']} recall={res['recall']:.2f} (min {res['min_recall']}) hallucinated={len(res['hallucinated'])} questions={res['questions']}")
    return 0 if res["verdict"] == "PASS" else 1
