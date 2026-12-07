"""Fail-closed guard: refuse any CLI command that could modify a client system."""
from __future__ import annotations

import re


class WriteAttempt(Exception):
    """Raised when a command is not provably read-only."""


BINARY = {"aws": "aws", "gcp": "gcloud", "github": "gh", "azure": "az"}
_AWS_OP = re.compile(r"^(describe|list|get)-[a-z0-9-]+$")
_AWS_EXTRA = {"generate-credential-report"}
_WRITE = {"create", "delete", "update", "patch", "set", "add", "remove", "deploy", "start", "stop",
          "restart", "reset", "ssh", "scp", "import", "purge", "rm", "mv", "cp", "apply",
          "set-iam-policy", "add-iam-policy-binding", "remove-iam-policy-binding"}
_READ = {"gcp": {"list", "describe", "get-iam-policy"}, "azure": {"list", "show"}}
_GH_BODY = {"-f", "-F", "--field", "--raw-field", "--input"}
_GH_READ_SUB = {"pr", "repo", "issue", "release", "run", "workflow"}


def assert_read_only(connector: str, argv: list[str]) -> None:
    if not argv or argv[0] != BINARY.get(connector):
        raise WriteAttempt(f"{connector}: expected binary {BINARY.get(connector)!r}, got {argv[:1]}")
    if connector == "aws":
        _aws(argv)
    elif connector == "github":
        _gh(argv)
    else:
        _verb_based(connector, argv)


def _aws(argv: list[str]) -> None:
    if len(argv) < 3 or argv[1].startswith("-") or argv[2].startswith("-"):
        raise WriteAttempt("aws: command must start with '<service> <operation>'")
    if not (_AWS_OP.match(argv[2]) or argv[2] in _AWS_EXTRA):
        raise WriteAttempt(f"aws: operation {argv[2]!r} is not read-only")


def _gh(argv: list[str]) -> None:
    if len(argv) >= 2 and argv[1] == "api":
        rest = argv[2:]
        for i, tok in enumerate(rest):
            if tok in _GH_BODY or tok.startswith(("--field=", "--raw-field=", "--input=")):
                raise WriteAttempt(f"gh api: {tok} sends a request body")
            method = None
            if tok in ("-X", "--method"):
                method = rest[i + 1] if i + 1 < len(rest) else ""
            elif tok.startswith("--method="):
                method = tok.split("=", 1)[1]
            elif tok.startswith("-X") and len(tok) > 2:
                method = tok[2:]
            if method is not None and method.upper() != "GET":
                raise WriteAttempt(f"gh api: method {method!r} not allowed")
        return
    if len(argv) >= 3 and argv[1] in _GH_READ_SUB and argv[2] in {"list", "view"}:
        return
    raise WriteAttempt(f"gh: {' '.join(argv[1:3])!r} is not an allowed read command")


def _verb_based(connector: str, argv: list[str]) -> None:
    positionals = [a for a in argv[1:] if not a.startswith("-")]
    bad = [a for a in positionals if a in _WRITE]
    if bad:
        raise WriteAttempt(f"{connector}: write verb {bad[0]!r}")
    if not any(a in _READ[connector] for a in positionals):
        raise WriteAttempt(f"{connector}: no read verb ({', '.join(sorted(_READ[connector]))})")
