"""Content loaders: training modules, questionnaires, policies, trust-center docs. Invalid files are skipped (name logged)."""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from trustkit.content import Questionnaire, TrainingModule, TRAINING_DIR
from trustkit.policies import parse_policy

from .core import Portal

log = logging.getLogger("trustportal.content")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_ROOT = Path(__file__).resolve().parents[2]


def content_root(p: Portal) -> Path:
    if p.content_dir:
        return Path(p.content_dir)
    if os.environ.get("TRUST_CONTENT"):
        return Path(os.environ["TRUST_CONTENT"])
    return TRAINING_DIR.parent


def _load_yaml_dir(d: Path, model) -> dict:
    out: dict = {}
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.y*ml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else [data]:
                obj = model.model_validate(item)
                out[obj.id] = obj
        except (ValidationError, yaml.YAMLError, OSError, TypeError):
            log.warning("skipping invalid content file %s", f.name)
    return out


def training_modules(p: Portal) -> dict[str, TrainingModule]:
    """Platform modules (content/training) + <client>/training; client modules override by id.
    Both are validated with the trustkit.content schema; invalid files are skipped."""
    mods = _load_yaml_dir(content_root(p) / "training", TrainingModule)
    mods.update(_load_yaml_dir(p.dir / "training", TrainingModule))
    return mods


def questionnaires(p: Portal) -> dict[str, Questionnaire]:
    qs = _load_yaml_dir(content_root(p) / "questionnaires", Questionnaire)
    qs.update(_load_yaml_dir(p.dir / "questionnaires", Questionnaire))
    return qs


# ------------------------------------------------------------------ policies
_FM = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n?(.*)\Z", re.S)


def policies(p: Portal) -> dict[str, dict]:
    """<client>/policies/*.md via trustkit.policies (front matter: id/title/version/owner_role/approved_at/...).
    Files that fail trustkit validation are skipped."""
    out: dict[str, dict] = {}
    d = p.dir / "policies"
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            pol = parse_policy(f)
        except ValueError:
            log.warning("skipping invalid policy file %s", f.name)
            continue
        if not ID_RE.match(pol.meta.id):
            continue
        m = _FM.match(pol.text)
        out[pol.meta.id] = {
            "id": pol.meta.id, "title": pol.meta.title, "version": pol.meta.version, "owner_role": pol.meta.owner_role,
            "approved_at": str(pol.meta.approved_at or ""), "approved_by": str(pol.meta.approved_by or ""),
            "evidence_for": list(pol.meta.evidence_for), "approved": pol.approved,
            "review_due": str(pol.review_due or ""), "body": m.group(1) if m else pol.text, "file": f.name,
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
    return out


# ------------------------------------------------------------------ trust-center documents
def trust_docs(p: Portal) -> list[dict]:
    """<client>/trustcenter/docs/*; optional index.yaml: [{file, title, gated}]. Default: title from file name, gated."""
    d = p.dir / "trustcenter" / "docs"
    if not d.is_dir():
        return []
    index: dict[str, dict] = {}
    idx = d / "index.yaml"
    if idx.exists():
        try:
            for item in yaml.safe_load(idx.read_text(encoding="utf-8")) or []:
                index[str(item["file"])] = item
        except (yaml.YAMLError, KeyError, TypeError):
            log.warning("invalid trustcenter docs index")
    docs = []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.name in ("index.yaml", ".gitkeep") or f.name.startswith("."):
            continue
        meta = index.get(f.name, {})
        docs.append({"id": hashlib.sha256(f.name.encode()).hexdigest()[:12], "file": f.name,
                     "title": str(meta.get("title") or f.stem.replace("-", " ").replace("_", " ").title()),
                     "gated": bool(meta.get("gated", True)), "path": f})
    return docs
