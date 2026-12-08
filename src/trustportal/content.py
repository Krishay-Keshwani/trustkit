"""Content loaders: training modules, questionnaires, policies, trust-center docs. Invalid files are skipped (name logged)."""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .core import Portal

log = logging.getLogger("trustportal.content")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_ROOT = Path(__file__).resolve().parents[2]


def content_root(p: Portal) -> Path:
    if p.content_dir:
        return Path(p.content_dir)
    return Path(os.environ.get("TRUST_CONTENT", str(REPO_ROOT / "content")))


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str
    options: list[str] = Field(min_length=2)
    answer: int

    @model_validator(mode="after")
    def _in_range(self):
        if not 0 <= self.answer < len(self.options):
            raise ValueError("answer index out of range")
        return self


class TrainingModule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    minutes: int = 10
    body_md: str = ""
    pass_score: int = Field(default=80, ge=1, le=100)
    questions: list[Question] = Field(min_length=1)

    @field_validator("id")
    @classmethod
    def _id(cls, v):
        if not ID_RE.match(v):
            raise ValueError("bad id")
        return v


class QItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    text: str
    type: Literal["yesno", "text", "choice"]
    options: list[str] = Field(default_factory=list)
    maps_to: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _choice(self):
        if self.type == "choice" and len(self.options) < 2:
            raise ValueError("choice question needs options")
        if not ID_RE.match(self.id):
            raise ValueError("bad question id")
        return self


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    questions: list[QItem]


class Questionnaire(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    sections: list[Section]

    @property
    def questions(self) -> list[QItem]:
        return [q for s in self.sections for q in s.questions]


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
        except (ValidationError, yaml.YAMLError, OSError, TypeError) as exc:
            log.warning("skipping invalid content file %s (%s)", f.name, type(exc).__name__)
    return out


def training_modules(p: Portal) -> dict[str, TrainingModule]:
    mods = _load_yaml_dir(content_root(p) / "training", TrainingModule)
    mods.update(_load_yaml_dir(p.dir / "training", TrainingModule))       # client modules override by id
    return mods


def questionnaires(p: Portal) -> dict[str, Questionnaire]:
    qs = _load_yaml_dir(content_root(p) / "questionnaires", Questionnaire)
    qs.update(_load_yaml_dir(p.dir / "questionnaires", Questionnaire))
    return qs


# ------------------------------------------------------------------ policies
def _front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("\n---", 1)
    if len(parts) < 2:
        return {}, text
    try:
        meta = yaml.safe_load(parts[0][3:]) or {}
    except yaml.YAMLError:
        return {}, text
    body = parts[1].split("\n", 1)[1] if "\n" in parts[1] else ""
    return (meta if isinstance(meta, dict) else {}), body


def policies(p: Portal) -> dict[str, dict]:
    out: dict[str, dict] = {}
    d = p.dir / "policies"
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        raw = f.read_bytes()
        meta, body = _front_matter(raw.decode("utf-8", errors="replace").replace("\r\n", "\n"))
        pid = str(meta.get("id") or f.stem)
        if not ID_RE.match(pid):
            continue
        ef = meta.get("evidence_for") or ["POL-01.M1"]
        out[pid] = {"id": pid, "title": str(meta.get("title") or f.stem), "version": str(meta.get("version", "1")),
                    "owner_role": str(meta.get("owner_role", "")), "approved_at": str(meta.get("approved_at") or ""),
                    "approved_by": str(meta.get("approved_by") or ""),
                    "evidence_for": [ef] if isinstance(ef, str) else [str(x) for x in ef],
                    "approved": bool(meta.get("approved_at") and meta.get("approved_by")),
                    "body": body, "file": f.name, "sha256": hashlib.sha256(raw).hexdigest()}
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
