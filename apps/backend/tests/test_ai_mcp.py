"""MCP client layer: tool namespacing, agent integration (via the mock LLM), timeouts,
down-server resilience, tool_deny filtering, and the ai:mcp capability gate.

Uses the mcp SDK's in-memory server<->client connection — no network, no subprocess.
"""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from upm_backend.ai.mcp import McpServerConfig, McpToolManager, parse_server_configs


def _test_server() -> FastMCP:
    srv = FastMCP("testsrv")

    @srv.tool()
    def ping(word: str) -> str:
        """Echo the word back."""
        return f"pong: {word}"

    @srv.tool()
    def secret() -> str:
        """A tool that should be deniable."""
        return "hidden"

    @srv.tool()
    async def slow() -> str:
        """Takes longer than the configured timeout."""
        await asyncio.sleep(5)
        return "too late"

    return srv


class InMemoryManager(McpToolManager):
    """McpToolManager wired to an in-memory FastMCP server instead of a transport."""

    def __init__(self, config: McpServerConfig, server: FastMCP, **kw) -> None:
        super().__init__([config], **kw)
        self._server = server

    async def _open_session(self, stack: AsyncExitStack, cfg: McpServerConfig):
        # The helper initializes the session itself.
        return await stack.enter_async_context(
            create_connected_server_and_client_session(self._server)
        )


@pytest.fixture()
def manager():
    m = InMemoryManager(McpServerConfig(name="testsrv", url="http://unused"), _test_server(),
                        tool_timeout_s=1)
    m.start()
    yield m
    m.stop()


def test_tools_are_listed_and_namespaced(manager):
    names = [d["name"] for d in manager.tool_defs()]
    assert "mcp_testsrv_ping" in names and "mcp_testsrv_slow" in names
    assert names == sorted(names)
    ping = next(d for d in manager.tool_defs() if d["name"] == "mcp_testsrv_ping")
    assert ping["description"].startswith("[MCP:testsrv]")
    assert ping["parameters"]["type"] == "object"


def test_call_roundtrip(manager):
    assert manager.call("mcp_testsrv_ping", {"word": "hi"}) == "pong: hi"


def test_call_timeout_returns_error(manager):
    out = manager.call("mcp_testsrv_slow", {})
    assert out.startswith("error:") and "timed out" in out


def test_unknown_tool_returns_error(manager):
    assert manager.call("mcp_testsrv_nope", {}).startswith("error:")


def test_tool_deny_filters():
    m = InMemoryManager(
        McpServerConfig(name="testsrv", url="http://unused", tool_deny=["secret"]),
        _test_server(), tool_timeout_s=1,
    )
    m.start()
    try:
        names = [d["name"] for d in m.tool_defs()]
        assert "mcp_testsrv_secret" not in names and "mcp_testsrv_ping" in names
        assert m.call("mcp_testsrv_secret", {}).startswith("error:")
    finally:
        m.stop()


def test_down_server_yields_no_tools_and_no_crash():
    # Real manager, http transport, nothing listening on the port.
    m = McpToolManager(
        [McpServerConfig(name="down", url="http://127.0.0.1:9/mcp")], tool_timeout_s=1
    )
    m.start()
    try:
        assert m.tool_defs() == []
        assert m.call("mcp_down_x", {}).startswith("error:")
    finally:
        m.stop()


def test_parse_server_configs():
    assert parse_server_configs("") == []
    assert parse_server_configs("not json") == []
    cfgs = parse_server_configs(
        '[{"name": "ch", "url": "http://mcp:8000/mcp", "tool_deny": ["run_query"]}]'
    )
    assert len(cfgs) == 1 and cfgs[0].name == "ch" and cfgs[0].tool_deny == ["run_query"]


# ----- end-to-end through the agent (mock LLM, real app) -------------------------

@pytest.fixture()
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.setenv("UPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("UPM_SECRET_KEY", "mcp-test-key")
    monkeypatch.setenv("UPM_LLM_PROVIDER", "mock")
    monkeypatch.setenv("UPM_MCP_ENABLED", "1")
    monkeypatch.setenv("UPM_MCP_SERVERS", '[{"name": "testsrv", "url": "http://unused"}]')
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

    from upm_backend.ai import mcp as mcp_mod
    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_control_plane.crypto import reset_cache
    from upm_dataplane import reset_gateway

    # Swap the real manager for the in-memory one at the build seam.
    def fake_build_manager(settings):
        if not settings.mcp_enabled:
            return None
        return InMemoryManager(McpServerConfig(name="testsrv", url="http://unused"),
                               _test_server(), tool_timeout_s=2)

    monkeypatch.setattr("upm_backend.services.build_manager", fake_build_manager)
    assert mcp_mod  # keep the import explicit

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


def test_agent_executes_mcp_tool_and_emits_action(app_client):
    from upm_backend.ai.providers import LLMResult, ToolCall, set_mock_script

    h = _auth(app_client)
    set_mock_script([
        LLMResult(tool_calls=[ToolCall(id="m1", name="mcp_testsrv_ping",
                                       args={"word": "upm"})]),
        LLMResult(text="The MCP server answered: pong: upm"),
    ])
    r = app_client.post("/api/ai/chat", headers=h, json={"message": "ping the mcp server"})
    assert r.status_code == 200, r.text
    body = r.json()
    mcp_actions = [a for a in body["actions"] if a["kind"] == "mcp"]
    assert mcp_actions and mcp_actions[0]["tool"] == "mcp_testsrv_ping"
    assert mcp_actions[0]["content"] == "pong: upm"


def test_viewer_without_ai_mcp_capability_gets_no_mcp_tools(app_client):
    from upm_backend.ai.providers import LLMResult, set_mock_script

    # Capture the tool list handed to the provider for a Viewer (no ai:mcp cap).
    seen: dict = {}

    class SpyProvider:
        def chat(self, messages, tools):
            seen["tools"] = [t["name"] for t in tools]
            return LLMResult(text="ok")

    import upm_backend.routers.ai as ai_router
    orig = ai_router.get_provider
    ai_router.get_provider = lambda s: SpyProvider()
    try:
        set_mock_script([])
        hv = _auth(app_client, "viewer@upm.com", "viewer12345")
        r = app_client.post("/api/ai/chat", headers=hv, json={"message": "hello"})
        assert r.status_code == 200, r.text
        assert not any(n.startswith("mcp_") for n in seen["tools"])

        hb = _auth(app_client)  # Builder holds ai:mcp
        app_client.post("/api/ai/chat", headers=hb, json={"message": "hello"})
        assert any(n.startswith("mcp_") for n in seen["tools"])
    finally:
        ai_router.get_provider = orig
