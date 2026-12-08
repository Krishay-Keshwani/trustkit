"""Content library: training modules, vendor questionnaires and policy templates.

Files live in `content/training/*.yaml`, `content/questionnaires/*.yaml` and `templates/policies/*.md`
(YAML front matter + markdown body). Every file is validated against the schemas below, and
cross-references (control ids, evidence spec ids) are checked against the catalog.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
TRAINING_DIR = REPO / "content" / "training"
QUESTIONNAIRE_DIR = REPO / "content" / "questionnaires"
POLICY_DIR = REPO / "templates" / "policies"
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_POLICY_ID = re.compile(r"^POL-\d{3}$")
_SPEC_ID = re.compile(r"^[A-Z]+-\d+\.[AM]\d+$")
PLACEHOLDER = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------- training
class TrainingQuestion(_Strict):
    q: str = Field(min_length=10)
    options: list[str] = Field(min_length=3, max_length=6)
    answer: int

    @model_validator(mode="after")
    def _check(self) -> "TrainingQuestion":
        if not 0 <= self.answer < len(self.options):
            raise ValueError("answer must be a valid index into options")
        if len(set(self.options)) != len(self.options):
            raise ValueError("options must be distinct")
        return self


class TrainingModule(_Strict):
    id: str
    title: str
    minutes: int = Field(ge=5, le=120)
    body_md: str = Field(min_length=200)
    pass_score: int = Field(default=80, ge=1, le=100)
    questions: list[TrainingQuestion] = Field(min_length=6, max_length=10)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _SLUG.match(v):
            raise ValueError("id must be lowercase kebab-case")
        return v

    def score(self, answers: list[int]) -> int:
        """Percentage correct (0-100) for a list of chosen option indexes."""
        if len(answers) != len(self.questions):
            raise ValueError("one answer per question is required")
        right = sum(1 for a, q in zip(answers, self.questions) if a == q.answer)
        return round(100 * right / len(self.questions))

    def passed(self, answers: list[int]) -> bool:
        return self.score(answers) >= self.pass_score


# ----------------------------------------------------------------------------- questionnaires
class QuestionnaireQuestion(_Strict):
    id: str
    text: str = Field(min_length=10)
    type: Literal["yesno", "text", "choice"]
    options: list[str] | None = None
    maps_to: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> "QuestionnaireQuestion":
        if self.type == "choice":
            if not self.options or len(self.options) < 2:
                raise ValueError("choice questions need at least two options")
        elif self.options:
            raise ValueError("options are only allowed for choice questions")
        return self


class QuestionnaireSection(_Strict):
    title: str
    questions: list[QuestionnaireQuestion] = Field(min_length=1)


class Questionnaire(_Strict):
    id: str
    title: str
    sections: list[QuestionnaireSection] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> "Questionnaire":
        ids = [q.id for s in self.sections for q in s.questions]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate question ids: {', '.join(sorted(dupes))}")
        return self

    def all_questions(self) -> list[QuestionnaireQuestion]:
        return [q for s in self.sections for q in s.questions]


# ----------------------------------------------------------------------------- policies
class PolicyMeta(_Strict):
    id: str
    title: str
    version: str
    owner_role: str
    review_cycle_months: int = Field(default=12, ge=1, le=60)
    evidence_for: list[str] = Field(min_length=1)
    approved_at: str | None = None
    approved_by: str | None = None

    @field_validator("version", mode="before")
    @classmethod
    def _version(cls, v: object) -> str:
        return str(v)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _POLICY_ID.match(v):
            raise ValueError("id must look like POL-123")
        return v

    @field_validator("evidence_for")
    @classmethod
    def _specs(cls, v: list[str]) -> list[str]:
        bad = [s for s in v if not _SPEC_ID.match(s)]
        if bad:
            raise ValueError(f"not evidence spec ids: {', '.join(bad)}")
        return v


class Policy(BaseModel):
    meta: PolicyMeta
    body: str
    path: Path | None = None

    def placeholders(self) -> set[str]:
        return set(PLACEHOLDER.findall(self.body))


def parse_policy(text: str, path: Path | None = None) -> Policy:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n(.*)\Z", text, flags=re.S)
    if not m:
        raise ValueError(f"{path or 'policy'}: missing YAML front matter")
    meta = PolicyMeta.model_validate(yaml.safe_load(m.group(1)))
    body = m.group(2).strip()
    if len(body) < 300:
        raise ValueError(f"{path or meta.id}: body is too short")
    return Policy(meta=meta, body=body, path=path)


# ----------------------------------------------------------------------------- loading
def _yaml_files(d: Path) -> list[Path]:
    return sorted(d.glob("*.yaml")) if d.exists() else []


def load_training(d: Path = TRAINING_DIR) -> dict[str, TrainingModule]:
    out: dict[str, TrainingModule] = {}
    for f in _yaml_files(d):
        mod = TrainingModule.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
        if mod.id != f.stem:
            raise ValueError(f"{f.name}: id {mod.id!r} must equal the file name")
        out[mod.id] = mod
    return out


def load_questionnaires(d: Path = QUESTIONNAIRE_DIR) -> dict[str, Questionnaire]:
    out: dict[str, Questionnaire] = {}
    for f in _yaml_files(d):
        q = Questionnaire.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
        if q.id != f.stem:
            raise ValueError(f"{f.name}: id {q.id!r} must equal the file name")
        out[q.id] = q
    return out


def load_policies(d: Path = POLICY_DIR) -> dict[str, Policy]:
    out: dict[str, Policy] = {}
    for f in sorted(d.glob("*.md")) if d.exists() else []:
        p = parse_policy(f.read_text(encoding="utf-8"), f)
        if p.meta.id in out:
            raise ValueError(f"{f.name}: duplicate policy id {p.meta.id}")
        out[p.meta.id] = p
    return out


def check_references(catalog: Catalog, questionnaires: dict[str, Questionnaire], policies: dict[str, Policy]) -> list[str]:
    """Return errors for any maps_to control id or evidence_for spec id missing from the catalog."""
    errors: list[str] = []
    for qn in questionnaires.values():
        for q in qn.all_questions():
            errors += [f"{qn.id}/{q.id}: unknown control {c}" for c in q.maps_to if c not in catalog.controls]
    for p in policies.values():
        for spec in p.meta.evidence_for:
            try:
                catalog.evidence_spec(spec)
            except ValueError:
                errors.append(f"{p.meta.id}: unknown evidence spec {spec}")
    return errors
