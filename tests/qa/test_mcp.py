import asyncio
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from trustkit.mcp_server import READ_ONLY_TOOLS, TrustTools, build_server, scrub

EMAIL_LIKE = "alice@example.com"


@pytest.fixture
def tools(client):
    return TrustTools("acme", environ={})


def test_get_status_summary(tools):
    r = tools.get_status()
    assert set(r["frameworks"]) == {"soc2-2017", "iso27001-2022"}
    assert r["controls"]["pass"] == 7 and "readiness" in r["note"]
    assert tools.get_status("soc2-2017")["frameworks"].keys() == {"soc2-2017"}
    assert "not in scope" in tools.get_status("hipaa")["error"]


def test_list_gaps_excludes_passing(tools):
    r = tools.list_gaps("soc2-2017")
    ids = {c["id"] for c in r["controls"]}
    assert "INC-01" in ids and "IAM-02" not in ids
    assert all(c["status"] != "pass" for c in r["controls"])
    assert all(x["status"] != "pass" for x in r["requirements"])


def test_get_control_has_status_and_evidence_ids(tools):
    r = tools.get_control("IAM-02")
    assert r["status"] == "pass" and r["evidence_ids"] and r["title"] == "Access approved and reviewed quarterly"
    assert {s["id"] for s in r["specs"]} >= {"IAM-02.M1", "IAM-02.M2"}      # automated specs may be added as the catalog grows
    assert r["mapped_requirements"]["soc2-2017"] == ["CC6.2", "CC6.3"]
    assert "error" in tools.get_control("NOPE-99")


def test_list_evidence_is_metadata_only(client, tools):
    r = tools.list_evidence("IAM-02")
    assert r["total"] == len(client.catalog.controls["IAM-02"].evidence) >= 2 and r["evidence"][0]["id"].startswith("EV-")
    for e in r["evidence"]:
        assert set(e) <= {"id", "collected_at", "sha256", "spec", "check", "result", "source", "zone", "dataset", "records", "kb"}
        assert "path" not in e and "note" not in e and "method" not in e
    assert "synthetic evidence" not in json.dumps(r)                 # file bytes never returned
    assert tools.list_evidence("IAM-02.M1")["total"] == 1
    assert tools.list_evidence("INC-01")["total"] == 0
    assert "error" in tools.list_evidence("ZZZ-01") and "error" in tools.list_evidence("IAM-02.M9")


def test_search_policies_only_approved(tools):
    r = tools.search_policies("retention of customer data after termination")
    assert r["results"][0]["policy_id"] == "POL-RET" and "90 days" in r["results"][0]["excerpt"]
    assert not any(x["policy_id"] == "POL-SEC" for x in tools.search_policies("secrets api keys vault")["results"])


def test_answer_question_cites_or_refuses(tools):
    ok = tools.answer_question("Is security awareness training provided to all personnel?")
    assert ok["outcome"] == "answered" and ok["citations"]["controls"] == ["HR-01"] and ok["citation_text"]
    no = tools.answer_question("Do you enforce multi-factor authentication?")
    assert no["outcome"] == "needs_human" and no["answer"].startswith("NEEDS HUMAN") and not no["citation_text"]


def test_request_task_refused_without_env(client):
    calls = []
    t = TrustTools("acme", run=lambda *a, **k: calls.append(a), environ={})
    r = t.request_task("Fix MFA", "details")
    assert r["ok"] is False and "refused" in r["error"] and calls == []
    t0 = TrustTools("acme", run=lambda *a, **k: calls.append(a), environ={"TRUST_MCP_ALLOW_TASKS": "0"})
    assert t0.request_task("x", "y")["ok"] is False and calls == []


def test_request_task_runs_trust_task_when_enabled(client):
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    t = TrustTools("acme", run=fake, environ={"TRUST_MCP_ALLOW_TASKS": "1"})
    r = t.request_task("Collect MFA export", "Ask the owner for the IdP MFA policy export")
    assert r == {"ok": True, "exit_code": 0}
    argv = calls[0]
    assert argv[-4:] == ["task", "acme", "Collect MFA export", "Ask the owner for the IdP MFA policy export"]
    assert t.request_task("", "b")["ok"] is False and t.request_task("t" * 201, "b")["ok"] is False
    assert len(calls) == 1


def test_no_email_or_identity_in_any_tool_output(client):
    c = client
    # an evidence note and a policy that contain an e-mail address must not surface
    c.store.add_bytes(b"x", name="n.txt", meta={"source": "manual", "spec": "IAM-02.M1", "note": f"from {EMAIL_LIKE}"})
    (c.dir / "policies" / "contact.md").write_text(
        f"---\nid: POL-CON\ntitle: Contact policy\napproved_at: 2026-11-01\n---\n# Contact\n\nReport incidents to {EMAIL_LIKE} within one business day of discovery.\n",
        encoding="utf-8")
    t = TrustTools("acme", environ={})
    outputs = [t.get_status(), t.list_gaps(), t.get_control("IAM-02"), t.list_evidence("IAM-02"),
               t.search_policies("report incidents contact"), t.answer_question("Whom do we report incidents to?")]
    assert EMAIL_LIKE not in json.dumps(outputs)
    assert "POL-CON" in json.dumps(outputs)               # policy itself was found, the address masked
    assert scrub({"a": ["x@y.io"]}) == {"a": ["[email removed]"]}


def test_in_process_session_lists_and_calls_tools(client):
    from mcp.client import Client

    server = build_server("acme", TrustTools("acme", environ={}))

    async def run():
        async with Client(server) as cli:
            listed = await cli.list_tools()
            names = {t.name for t in listed.tools}
            res = await cli.call_tool("get_control", {"id": "HR-01"})
            refused = await cli.call_tool("request_task", {"title": "t", "body": "b"})
            return listed, names, res, refused

    listed, names, res, refused = asyncio.run(run())
    assert names == set(READ_ONLY_TOOLS) | {"request_task"}
    ro = {t.name: t.annotations.read_only_hint for t in listed.tools}
    assert all(ro[n] is True for n in READ_ONLY_TOOLS) and ro["request_task"] is False
    assert "HR-01" in json.dumps(res.model_dump(mode="json"))
    assert "refused" in json.dumps(refused.model_dump(mode="json"))


def test_stdio_server_process_speaks_mcp_and_keeps_stdout_clean(client, tmp_path):
    """Spawn `trust mcp acme` for real; the first stdout line must be JSON-RPC, never log noise."""
    env = {**os.environ, "TRUST_HOME": str(client.dir.parents[1])}
    env.pop("TRUST_MCP_ALLOW_TASKS", None)
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    p = subprocess.run([sys.executable, "-m", "trustkit.cli", "mcp", "acme"], input=req + "\n", capture_output=True,
                       text=True, env=env, timeout=60)
    first = p.stdout.strip().splitlines()[0]
    msg = json.loads(first)
    assert msg["id"] == 1 and "result" in msg


def test_unknown_client_fails_fast(trust_home):
    with pytest.raises(FileNotFoundError):
        TrustTools("nope")
