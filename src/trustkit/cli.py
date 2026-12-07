"""`trust` command-line interface.

Commands live in `trustkit/commands/*.py`. Each module exposes `register(sub)` which adds its
subparsers and sets `func=<handler(args) -> int>`. Modules are discovered automatically, so new
capabilities never need to edit this file.
"""
from __future__ import annotations

import argparse
import sys

from . import commands
from .readonly import WriteAttempt


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trust", description="Local-first multi-framework compliance engine")
    p.add_argument("--no-git", action="store_true", help="do not commit in the client repo")
    sub = p.add_subparsers(dest="cmd", required=True)
    commands.register_all(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ValueError, FileExistsError, FileNotFoundError, WriteAttempt) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
