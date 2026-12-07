"""Helpers shared by command modules."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..catalog import Catalog
from ..client import client_dir, git_commit, load_program
from ..evidence import EvidenceStore
from ..models import Program


@dataclass
class Ctx:
    slug: str
    dir: Path
    program: Program
    catalog: Catalog
    store: EvidenceStore


def ctx(slug: str) -> Ctx:
    program = load_program(slug)
    d = client_dir(slug)
    return Ctx(slug, d, program, Catalog.for_client(d), EvidenceStore(d))


def commit(args, slug: str, msg: str) -> None:
    if not getattr(args, "no_git", False):
        git_commit(client_dir(slug), msg)


def subparsers(sub, name: str, help: str = ""):
    """Get-or-create a nested command group, so several modules can add verbs to one noun."""
    choices = sub.choices
    if name in choices:
        parser = choices[name]
        return parser._trust_sub  # type: ignore[attr-defined]
    parser = sub.add_parser(name, help=help)
    nested = parser.add_subparsers(dest="sub", required=True)
    parser._trust_sub = nested  # type: ignore[attr-defined]
    return nested
