"""pytest plugin used by `trust parity`: record collected node ids, deselect to a wanted set, record outcomes.

Driven by env vars (set by trustkit.parity only): PARITY_COLLECT, PARITY_SELECT, PARITY_RESULTS.
"""
from __future__ import annotations

import json
import os

_outcomes: dict[str, str] = {}


def pytest_collection_modifyitems(config, items):
    sel = os.environ.get("PARITY_SELECT")
    if sel:
        with open(sel, encoding="utf-8") as fh:
            wanted = set(json.load(fh))
        dropped = [i for i in items if i.nodeid not in wanted]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = [i for i in items if i.nodeid in wanted]
    out = os.environ.get("PARITY_COLLECT")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump([i.nodeid for i in items], fh)


def pytest_runtest_logreport(report):
    cur = _outcomes.get(report.nodeid)
    if report.failed:
        _outcomes[report.nodeid] = "failed"
    elif report.skipped:
        _outcomes[report.nodeid] = "skipped" if cur != "failed" else cur
    elif report.when == "call" and cur is None:
        _outcomes[report.nodeid] = "passed"


def pytest_sessionfinish(session):
    out = os.environ.get("PARITY_RESULTS")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(_outcomes, fh)
