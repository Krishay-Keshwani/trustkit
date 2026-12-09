"""Client program folders: one git repo per client under $TRUST_HOME/clients/<slug>."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import yaml

from .catalog import Catalog
from .models import Program

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
SUBDIRS = ["evidence/files", "policies", "risks", "vendors", "reports", "status", "pbc", "commitments"]
# Evidence is hashed byte-for-byte; git must never rewrite line endings in a client repo.
GITATTRIBUTES = "* -text\n"
PROGRAM_HEADER = """\
# Compliance program definition. Edit 'systems' to enable automated checks.
# Credentials: NAMES only (AWS profile, gcloud configuration, env var name). Never values.
# Example:
# systems:
#   aws: {profile: acme-ro, account_id: "111122223333", region: ap-south-1}
#   github: {org: acme, token_env: ACME_GH_TOKEN, repos: [{name: api, branch: main}]}
#   gcp: {project: acme-prod, configuration: acme-ro}
# agent_access: status-only | pseudonymised | full   (what the AI agent may read; default pseudonymised)
# exclusions:
#   - {control: HR-02, reason: "No employees; contractors screened by EOR (see vendors)"}
"""


def trust_home() -> Path:
    return Path(os.environ.get("TRUST_HOME", str(Path.home() / "compliance")))


def client_dir(slug: str) -> Path:
    if not SLUG.match(slug):
        raise ValueError(f"slug must be lowercase kebab-case, got {slug!r}")
    return trust_home() / "clients" / slug


def load_program(slug: str) -> Program:
    f = client_dir(slug) / "program.yaml"
    if not f.exists():
        raise FileNotFoundError(f"unknown client {slug!r}: {f} missing (run 'trust client init')")
    program = Program.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
    if program.slug != slug:
        raise ValueError(f"program.yaml slug {program.slug!r} does not match folder {slug!r}")
    return program


LOCAL_IDENTITY = ("trustkit", "trustkit@localhost.invalid")   # non-routable; client repos are never pushed


def ensure_identity(d: Path) -> None:
    """Give the client repo a local commit identity if git has none (fresh machines); never touches global config."""
    ok = all(subprocess.run(["git", "-C", str(d), "var", v], capture_output=True).returncode == 0
             for v in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"))
    if not ok:
        subprocess.run(["git", "-C", str(d), "config", "user.name", LOCAL_IDENTITY[0]], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(d), "config", "user.email", LOCAL_IDENTITY[1]], check=True, capture_output=True)


def git_commit(d: Path, message: str) -> None:
    ensure_identity(d)
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True, capture_output=True)
    r = subprocess.run(["git", "-C", str(d), "commit", "-q", "-m", message], capture_output=True, text=True)
    if r.returncode not in (0, 1):          # 1 = nothing to commit
        raise RuntimeError(r.stderr.strip())


def init_client(slug: str, name: str, frameworks: list[str], catalog: Catalog, run_git: bool = True) -> Path:
    d = client_dir(slug)
    unknown = [f for f in frameworks if f not in catalog.frameworks]
    if unknown:
        raise ValueError(f"unknown framework(s): {', '.join(unknown)}; known: {', '.join(sorted(catalog.frameworks))}")
    if d.exists():
        raise FileExistsError(f"{d} already exists")
    program = Program(slug=slug, name=name, frameworks=frameworks)
    for sub in SUBDIRS:
        (d / sub).mkdir(parents=True)
        (d / sub / ".gitkeep").touch()
    (d / ".gitattributes").write_text(GITATTRIBUTES, encoding="utf-8")
    (d / "program.yaml").write_text(PROGRAM_HEADER + yaml.safe_dump(program.model_dump(mode="json"), sort_keys=False),
                                    encoding="utf-8")
    eng = (TEMPLATES / "engagement.md").read_text(encoding="utf-8")
    (d / "engagement.md").write_text(eng.replace("<Client name>", name).replace("<client-slug>", slug), encoding="utf-8")
    if run_git:
        from .repo_guard import install_hook

        subprocess.run(["git", "init", "-q", str(d)], check=True)
        install_hook(d)                       # client repos must never be pushed anywhere
        git_commit(d, f"init {slug}")
    return d
