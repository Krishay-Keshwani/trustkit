import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from qa_fixtures import run_async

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

    listed, names, res, refused = run_async(run())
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


# ----------------------------------------------------------------------------- per-client data-access level
import yaml  # noqa: E402

from trustkit.datasets import import_csv  # noqa: E402
from trustkit.mcp_server import STATUS_ONLY_TOOLS, access_level, tools_for_level  # noqa: E402

PEOPLE_EMAIL = "carol.private@example.com"


def set_level(client, level):
    f = client.dir / "program.yaml"
    prog = yaml.safe_load(f.read_text(encoding="utf-8"))
    if level is None:
        prog.pop("agent_access", None)
    else:
        prog["agent_access"] = level
    f.write_text(yaml.safe_dump(prog), encoding="utf-8")


def with_dataset(client, tmp_path):
    csv_file = tmp_path / "people.csv"
    csv_file.write_text(f"Email,Status\n{PEOPLE_EMAIL},active\n", encoding="utf-8")
    import_csv(client.dir, client.store, client.program, "people", csv_file, {"email": "Email", "status": "Status"}, source="hr-csv")


def names_at(client, level):
    set_level(client, level)
    return {t.name for t in run_async(_list(build_server("acme", TrustTools("acme", environ={}))))}


async def _list(server):
    from mcp.client import Client
    async with Client(server) as cli:
        return (await cli.list_tools()).tools


def test_default_level_is_pseudonymised_and_unknown_fails_closed(client):
    set_level(client, None)
    assert access_level(client.program) == "pseudonymised"
    assert access_level(SimpleNamespace(agent_access="root")) == "status-only"
    assert access_level(SimpleNamespace(agent_access="status-only")) == "status-only"
    assert access_level(SimpleNamespace(agent_access="full")) == "full"
    assert tools_for_level("status-only") == STATUS_ONLY_TOOLS
    assert set(tools_for_level("full")) == set(READ_ONLY_TOOLS) and "list_evidence" in tools_for_level("pseudonymised")


def test_status_only_exposes_five_tools_and_hides_evidence_ids(client):
    set_level(client, "status-only")
    assert names_at(client, "status-only") == {"get_status", "list_gaps", "get_control", "search_policies", "answer_question"}
    t = TrustTools("acme", environ={"TRUST_MCP_ALLOW_TASKS": "1"})
    c = t.get_control("IAM-02")
    assert c["status"] == "pass" and "evidence_ids" not in c and c["data_access"] == "status-only"
    assert all("evidence_id" not in s for s in c["specs"]) and "EV-" not in json.dumps(c)
    a = t.answer_question("Is security awareness training provided to all personnel?")
    assert a["outcome"] == "answered" and a["citations"]["controls"] == ["HR-01"] and a["citations"]["evidence_ids"] == []
    assert "EV-" not in json.dumps(a)
    assert "error" in t.list_evidence("IAM-02") and "pseudonymised or full" in t.list_evidence("IAM-02")["error"]
    assert "data-access level" in t.request_task("x", "y")["error"]
    assert t.get_status()["frameworks"] and t.list_gaps()["controls"] and t.search_policies("retention")["results"]
    assert "EV-" not in json.dumps([t.get_status(), t.list_gaps(), t.search_policies("retention")])


@pytest.mark.parametrize("level", ["pseudonymised", "full"])
def test_pseudonymised_and_full_add_evidence_metadata_and_task_tool(client, level):
    assert names_at(client, level) == set(READ_ONLY_TOOLS) | {"request_task"}
    t = TrustTools("acme", environ={})
    c = t.get_control("IAM-02")
    assert c["evidence_ids"] and c["data_access"] == level and any(s.get("evidence_id") for s in c["specs"])
    e = t.list_evidence("IAM-02")
    assert e["total"] >= 2 and e["evidence"][0]["id"].startswith("EV-")
    assert t.answer_question("Is security awareness training provided to all personnel?")["citations"]["evidence_ids"]
    assert "refused" in t.request_task("t", "b")["error"]               # still refused unless the operator opts in


@pytest.mark.parametrize("level", ["status-only", "pseudonymised", "full"])
def test_no_level_ever_returns_bytes_identities_or_salt(client, tmp_path, level):
    with_dataset(client, tmp_path)
    c = client
    c.store.add_bytes(b"x", name="n.txt", meta={"source": "manual", "spec": "IAM-02.M1", "note": f"owner {PEOPLE_EMAIL}"})
    set_level(client, level)
    salt = (client.dir / "datasets" / ".salt")
    assert salt.exists()
    secret = salt.read_bytes().strip().decode("ascii", "ignore")
    t = TrustTools("acme", environ={})
    outputs = [t.get_status(), t.list_gaps(), t.get_control("IAM-02"), t.list_evidence("IAM-02"), t.list_evidence("IAM-02.M1"),
               t.search_policies("retention"), t.answer_question("How long is customer data retained after termination?")]
    blob = json.dumps(outputs)
    assert PEOPLE_EMAIL not in blob and "carol" not in blob
    assert secret and secret not in blob and "synthetic evidence" not in blob          # no salt, no file bytes
    assert '"path"' not in blob and "_identities" not in blob
    if level != "status-only":
        for e in t.list_evidence("IAM-02")["evidence"]:
            assert set(e) <= {"id", "collected_at", "sha256", "spec", "check", "result", "source", "zone", "dataset", "records", "kb"}


def _commitments(client, counterparty="Globex"):
    import yaml as _y
    (client.dir / "commitments").mkdir(exist_ok=True)
    (client.dir / "commitments" / "register.yaml").write_text(_y.safe_dump({"commitments": [
        {"id": "COM-001", "counterparty": counterparty, "source": "dpa", "document": "Globex DPA v2", "clause": "s7",
         "summary": "Breach notice within 48h", "controls": ["IAM-02"], "owner_role": "CTO", "status": "active"},
        {"id": "COM-002", "counterparty": counterparty, "source": "sla", "document": "Globex SLA", "summary": "Backups daily",
         "controls": ["BCP-01"], "owner_role": "CTO", "status": "active"},
        {"id": "COM-003", "counterparty": counterparty, "source": "msa", "document": "Old MSA", "summary": "x",
         "controls": ["IAM-02"], "owner_role": "CTO", "status": "expired"}]}), encoding="utf-8")


@pytest.mark.parametrize("level", ["pseudonymised", "full"])
def test_list_commitments_with_state_and_control_filter(client, level):
    _commitments(client)
    set_level(client, level)
    t = TrustTools("acme", environ={})
    out = t.list_commitments()
    ids = [x["id"] for x in out["commitments"]]
    assert ids == ["COM-001", "COM-002"]                                     # active only
    by = {x["id"]: x for x in out["commitments"]}
    assert by["COM-001"]["state"] == "on track"                              # IAM-02 passes in this fixture
    assert by["COM-002"]["state"] in {"at risk", "not tracked"}
    assert [x["id"] for x in t.list_commitments(control="IAM-02")["commitments"]] == ["COM-001"]
    assert "list_commitments" in names_at(client, level)


def test_list_commitments_denied_at_status_only_and_empty_without_register(client):
    set_level(client, "status-only")
    _commitments(client, counterparty="HiddenCustomer")
    t = TrustTools("acme", environ={})
    assert "list_commitments" not in names_at(client, "status-only")
    r = t.list_commitments()
    assert "error" in r and "HiddenCustomer" not in json.dumps(r)
    set_level(client, "pseudonymised")
    (client.dir / "commitments" / "register.yaml").unlink()
    assert t.list_commitments() == {"commitments": [], "note": "no commitments register for this client"}
