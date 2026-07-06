"""AI assistant tests using the mock provider (no real LLM needed): the tool loop runs a
read-only SQL answer and an agent 'save' (create_dashboard)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("UPM_SECRET_KEY", "ai-test-key")
    monkeypatch.setenv("UPM_LLM_PROVIDER", "mock")
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_control_plane.crypto import reset_cache
    from upm_dataplane import reset_gateway

    get_settings.cache_clear()
    reset_engine()
    reset_gateway()
    reset_cache()

    from upm_backend.seed import seed_users_and_project

    init_db()
    with session_scope() as session:
        seed_users_and_project(session)
    from upm_backend.main import create_app

    with TestClient(create_app()) as c:
        yield c
    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def _auth(client, email="builder@upm.com", password="builder12345"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _load(client, h):
    csv = b"region,traffic\nNorth,10\nNorth,30\nSouth,20\n"
    up = client.post("/api/ingest/uploads", headers=h, files={"file": ("t.csv", csv, "text/csv")})
    job = client.post("/api/jobs", headers=h, json={
        "name": "load_t", "source": {"kind": "csv", "upload_id": up.json()["id"], "columns": []},
        "target_table": "t", "schedule": {"every": "1d"}, "load_mode": "full",
    })
    client.post(f"/api/jobs/{job.json()['id']}/run", headers=h)


def test_status_reports_provider(client):
    s = client.get("/api/ai/status", headers=_auth(client)).json()
    assert s["enabled"] is True and s["provider"] == "mock"


def test_agent_runs_readonly_sql(client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)
    _load(client, h)
    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="c1", name="run_readonly_sql",
                                       args={"sql": 'SELECT count(*) AS n FROM "t"'})]),
        LLMResult(text="There are 3 rows."),
    ])
    r = client.post("/api/ai/chat", headers=h, json={"message": "how many rows in t?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "3 rows" in body["reply"]
    sql_actions = [a for a in body["actions"] if a["kind"] == "sql"]
    assert sql_actions and sql_actions[0]["rows"][0]["n"] == 3


def test_agent_profiles_table(client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)
    _load(client, h)
    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="p1", name="profile_table", args={"table": "t"})]),
        LLMResult(text="t has 3 rows over region and traffic."),
    ])
    r = client.post("/api/ai/chat", headers=h, json={"message": "what's in table t?"})
    assert r.status_code == 200, r.text
    profiles = [a for a in r.json()["actions"] if a["kind"] == "table_profile"]
    assert profiles, r.json()["actions"]
    result = profiles[0]["result"]
    assert result["meta"]["table"] == "t" and result["meta"]["row_count"] == 3
    names = {c["name"] for c in result["columns"]}
    assert {"region", "traffic"} <= names


def test_agent_reads_docs(client, tmp_path):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)  # builder holds job:author, needed to build the graph
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "policy.md").write_text(
        "---\ntitle: Refund Policy\ntags:\n  - policy\n---\n# Refund Policy\nRefunds within 30 days.\n",
        encoding="utf-8",
    )
    client.post("/api/graph/build", headers=h, json={"docs_dir": str(vault)})

    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="s1", name="search_docs", args={"query": "refund"})]),
        LLMResult(tool_calls=[ToolCall(id="r1", name="read_doc", args={"node_id": "doc:policy"})]),
        LLMResult(text="Per the Refund Policy, refunds are within 30 days."),
    ])
    r = client.post("/api/ai/chat", headers=h, json={"message": "what's our refund policy?"})
    assert r.status_code == 200, r.text
    docs = [a for a in r.json()["actions"] if a["kind"] == "doc"]
    assert docs and docs[0]["title"] == "Refund Policy"
    assert "30 days" in docs[0]["content"]


def test_agent_can_create_dashboard(client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)
    _load(client, h)
    pid = client.get("/api/projects", headers=h).json()[0]["id"]
    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="c2", name="create_dashboard", args={
            "name": "AI Dash", "project_id": pid,
            "widgets": [{"id": "w1", "type": "bar", "title": "by region",
                         "source": {"table": "t"},
                         "query": {"table": "t", "aggregations": [{"fn": "sum", "col": "traffic", "as": "v"}],
                                   "groupBy": ["region"]}, "viz": {"x": "region", "y": "v"},
                         "grid": {"x": 0, "y": 0, "w": 6, "h": 6}}],
        })]),
        LLMResult(text="Built the dashboard."),
    ])
    r = client.post("/api/ai/chat", headers=h, json={"message": "build a dashboard of traffic by region"})
    assert r.status_code == 200, r.text
    created = [a for a in r.json()["actions"] if a["kind"] == "created_dashboard"]
    assert created
    dashboards = client.get(f"/api/projects/{pid}/dashboards", headers=h).json()
    assert any(d["name"] == "AI Dash" for d in dashboards)


def test_conversation_persists_across_reopen(client):
    from upm_backend.ai.providers import LLMResult, set_mock_script

    h = _auth(client)
    set_mock_script([LLMResult(text="Hi there!")])
    r = client.post("/api/ai/chat", headers=h, json={"message": "hello"})
    conv_id = r.json()["conversation_id"]
    assert conv_id

    # A second turn in the same conversation.
    set_mock_script([LLMResult(text="Still here.")])
    client.post("/api/ai/chat", headers=h, json={"message": "you there?", "conversation_id": conv_id})

    # "Reopen": the conversation + both turns are persisted server-side.
    convs = client.get("/api/ai/conversations", headers=h).json()
    assert any(c["id"] == conv_id for c in convs)
    msgs = client.get(f"/api/ai/conversations/{conv_id}", headers=h).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[0]["content"] == "hello" and msgs[1]["content"] == "Hi there!"

    # Conversations are private to the user.
    hv = _auth(client, "viewer@upm.com", "viewer12345")
    assert client.get(f"/api/ai/conversations/{conv_id}", headers=hv).status_code == 404


def test_remember_tool_stores_long_term_memory(client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)
    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="m1", name="remember",
                                       args={"fact": "prefers 3G KPIs for Upper Egypt"})]),
        LLMResult(text="Noted — I'll remember that."),
    ])
    r = client.post("/api/ai/chat", headers=h, json={"message": "always focus on 3G in Upper Egypt"})
    assert any(a["kind"] == "remembered" for a in r.json()["actions"])

    mem = client.get("/api/ai/memory", headers=h).json()
    assert any("3G KPIs for Upper Egypt" in m["content"] for m in mem)

    # Manual memory CRUD also works.
    add = client.post("/api/ai/memory", headers=h, json={"content": "call me Captain"})
    assert add.status_code == 201
    assert client.delete(f"/api/ai/memory/{add.json()['id']}", headers=h).status_code == 204


def test_chat_stream_emits_tokens_and_persists(client):
    from upm_backend.ai.providers import LLMResult, set_mock_script

    h = _auth(client)
    set_mock_script([LLMResult(text="Hello streamed world")])
    events = []
    with client.stream("POST", "/api/ai/chat/stream", headers=h, json={"message": "hi"}) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line and line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    types = [e["type"] for e in events]
    assert "token" in types and "done" in types
    done = next(e for e in events if e["type"] == "done")
    assert "Hello streamed world" in done["reply"]

    conv_id = done["conversation_id"]
    msgs = client.get(f"/api/ai/conversations/{conv_id}", headers=h).json()["messages"]
    assert any(m["role"] == "assistant" and "streamed" in m["content"] for m in msgs)


def test_long_conversation_creates_summary(client):
    from upm_backend.ai.providers import LLMResult, set_mock_script
    from upm_control_plane import session_scope
    from upm_control_plane.models import AiMessage

    h = _auth(client)
    set_mock_script([LLMResult(text="ok") for _ in range(80)])
    conv_id = None
    for i in range(16):
        r = client.post("/api/ai/chat", headers=h,
                        json={"message": f"question number {i}", "conversation_id": conv_id})
        assert r.status_code == 200, r.text
        conv_id = r.json()["conversation_id"]

    # A rolling summary row was created (once, refreshed in place).
    with session_scope() as s:
        summaries = (
            s.query(AiMessage)
            .filter(AiMessage.conversation_id == conv_id, AiMessage.role == "summary").count()
        )
        total = s.query(AiMessage).filter(AiMessage.conversation_id == conv_id).count()
    assert summaries == 1

    # The conversation the UI shows excludes the summary row.
    msgs = client.get(f"/api/ai/conversations/{conv_id}", headers=h).json()["messages"]
    assert all(m["role"] in ("user", "assistant") for m in msgs)
    assert len(msgs) == total - 1


def test_remember_dedupes(client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(client)
    for _ in range(2):
        set_mock_script([
            LLMResult(tool_calls=[ToolCall(id="m1", name="remember",
                                           args={"fact": "prefers 3G KPIs"})]),
            LLMResult(text="noted"),
        ])
        client.post("/api/ai/chat", headers=h, json={"message": "remember I like 3G"})
    mem = client.get("/api/ai/memory", headers=h).json()
    assert sum(1 for m in mem if m["content"] == "prefers 3G KPIs") == 1


def test_compact_mode_limits_tools(client, monkeypatch):
    from upm_backend.ai.providers import LLMResult
    from upm_backend.config import get_settings

    monkeypatch.setenv("UPM_LLM_COMPACT", "1")
    get_settings.cache_clear()

    seen: dict = {}

    class Spy:
        def chat(self, messages, tools):
            seen["names"] = {t["name"] for t in tools}
            return LLMResult(text="ok")

    import upm_backend.routers.ai as ai_router
    orig = ai_router.get_provider
    ai_router.get_provider = lambda s: Spy()
    try:
        h = _auth(client)
        r = client.post("/api/ai/chat", headers=h, json={"message": "hi"})
        assert r.status_code == 200, r.text
        assert seen["names"] == {
            "list_tables", "profile_table", "run_readonly_sql", "get_briefing",
            "search_docs", "propose_chart", "remember",
        }
    finally:
        ai_router.get_provider = orig
        monkeypatch.delenv("UPM_LLM_COMPACT", raising=False)
        get_settings.cache_clear()


def test_chat_503_when_disabled(client, monkeypatch):
    monkeypatch.setenv("UPM_LLM_PROVIDER", "none")
    from upm_backend.config import get_settings
    get_settings.cache_clear()
    h = _auth(client)
    r = client.post("/api/ai/chat", headers=h, json={"message": "hi"})
    assert r.status_code == 503
    get_settings.cache_clear()
