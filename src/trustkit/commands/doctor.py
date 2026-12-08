"""`trust doctor [--fix]`: health and safety checks across all client repos."""
from __future__ import annotations

from ..client import GITATTRIBUTES, trust_home
from ..repo_guard import check_client_repo, install_hook
from . import core


def register(sub) -> None:
    p = sub.add_parser("doctor", help="check every client repo: no git remotes, push guard, eol safety")
    p.add_argument("--fix", action="store_true", help="install missing push guards / .gitattributes (never removes remotes)")
    p.set_defaults(func=cmd_doctor)


def _repo_guard_monitor_hook(ctx, old, new, changes):
    return [p for p in check_client_repo(ctx.dir) if p.startswith("SECURITY")]


if _repo_guard_monitor_hook not in core.MONITOR_HOOKS:
    core.MONITOR_HOOKS.append(_repo_guard_monitor_hook)


def cmd_doctor(args) -> int:
    root = trust_home() / "clients"
    repos = sorted(p for p in root.iterdir() if p.is_dir() and (p / "program.yaml").exists()) if root.exists() else []
    bad = 0
    for repo in repos:
        problems = check_client_repo(repo)
        if args.fix and problems:
            if any("pre-push" in p for p in problems):
                install_hook(repo)
            if any(".gitattributes" in p for p in problems) and (repo / ".git").exists():
                (repo / ".gitattributes").write_text(GITATTRIBUTES, encoding="utf-8")
            problems = check_client_repo(repo)
        for p in problems:
            print(p)
        print(f"{'OK   ' if not problems else 'FAIL '} {repo.name}")
        bad += bool(problems)
    print(f"{len(repos)} client repos checked, {bad} with problems")
    return 1 if bad else 0
