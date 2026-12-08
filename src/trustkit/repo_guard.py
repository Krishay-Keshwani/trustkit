"""Client repos hold client data and must never be pushed anywhere.

Defences: a pre-push hook installed at `trust client init` that refuses every push, `trust doctor`
(scans all clients; --fix reinstalls hooks but never touches remotes), and a monitor hook that
reports any client repo that gained a git remote. Remote URLs are never printed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

HOOK = """#!/bin/sh
# Installed by trustkit. This repository holds CLIENT DATA (evidence, datasets, registers).
# Client data must never be sent to outside services, so every push is refused.
echo "trustkit: refusing to push - this is a client data repository (never push client repos)." >&2
exit 1
"""


def install_hook(repo: Path) -> bool:
    hooks = Path(repo) / ".git" / "hooks"
    if not hooks.parent.exists():
        return False
    hooks.mkdir(parents=True, exist_ok=True)
    f = hooks / "pre-push"
    f.write_text(HOOK, encoding="utf-8", newline="\n")
    try:
        f.chmod(0o755)
    except OSError:  # pragma: no cover - Windows ignores mode bits; git-bash runs the hook anyway
        pass
    return True


def remotes(repo: Path) -> list[str]:
    r = subprocess.run(["git", "-C", str(repo), "remote"], capture_output=True, text=True)
    return [x for x in r.stdout.split() if x] if r.returncode == 0 else []


def check_client_repo(repo: Path) -> list[str]:
    repo = Path(repo)
    if not (repo / ".git").exists():
        return [f"{repo.name}: not a git repository (evidence history is not versioned)"]
    problems = []
    names = remotes(repo)
    if names:
        problems.append(f"SECURITY {repo.name}: client repo has git remote(s) {', '.join(names)} - "
                        f"remove with: git -C <client dir> remote remove <name>")
    hook = repo / ".git" / "hooks" / "pre-push"
    if not hook.exists() or "trustkit" not in hook.read_text(encoding="utf-8", errors="ignore"):
        problems.append(f"{repo.name}: pre-push guard hook missing (run: trust doctor --fix)")
    ga = repo / ".gitattributes"
    if not ga.exists() or "-text" not in ga.read_text(encoding="utf-8"):
        problems.append(f"{repo.name}: .gitattributes '* -text' missing (evidence hashes at risk)")
    return problems
