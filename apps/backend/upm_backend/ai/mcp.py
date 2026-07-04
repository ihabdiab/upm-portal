"""MCP client layer: connect to configured MCP servers and expose their tools to the agent.

Tools are namespaced ``mcp_<server>_<tool>`` and merged into the agent's tool list (gated by
the ``ai:mcp`` capability in agent.py). The agent loop is synchronous while the mcp SDK is
async, so the manager owns a daemon thread running its own asyncio loop.

The SDK's transport context managers use anyio cancel scopes that must be entered and exited
by the same task — each server connection therefore lives in its own long-lived task that
opens the transport, publishes the session, and waits for a close signal.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextlib import AsyncExitStack

from pydantic import BaseModel, ValidationError

log = logging.getLogger("upm.ai.mcp")

_CONNECT_TIMEOUT_S = 8.0
_RECONNECT_COOLDOWN_S = 30.0


class McpServerConfig(BaseModel):
    name: str
    transport: str = "http"  # http | stdio
    url: str | None = None
    auth_token: str | None = None
    command: str | None = None
    args: list[str] = []
    env: dict[str, str] = {}
    enabled: bool = True
    tool_deny: list[str] = []


def parse_server_configs(raw: str) -> list[McpServerConfig]:
    if not raw.strip():
        return []
    try:
        entries = json.loads(raw)
        return [McpServerConfig(**e) for e in entries]
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        log.warning("UPM_MCP_SERVERS is not a valid server list (%s); MCP disabled", e)
        return []


def _tool_name(server: str, tool: str) -> str:
    # OpenAI-compat function names must match [a-zA-Z0-9_-] and stay short.
    return re.sub(r"[^a-zA-Z0-9_-]", "_", f"mcp_{server}_{tool}")[:64]


class _ServerConn:
    def __init__(self, config: McpServerConfig) -> None:
        self.config = config
        self.session = None
        self.tools: list = []
        self.name_map: dict[str, str] = {}  # namespaced -> original tool name
        self.task: asyncio.Task | None = None
        self.closed: asyncio.Event | None = None
        self.last_attempt = 0.0
        self.warned = False


class McpToolManager:
    def __init__(self, servers: list[McpServerConfig], *, tool_timeout_s: int = 30) -> None:
        self._conns = [_ServerConn(c) for c in servers if c.enabled]
        self._timeout = tool_timeout_s
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ----- lifecycle -------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None or not self._conns:
            return
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="mcp-client", daemon=True
        )
        self._thread.start()
        fut = asyncio.run_coroutine_threadsafe(self._connect_all(), self._loop)
        try:
            fut.result(timeout=_CONNECT_TIMEOUT_S * max(len(self._conns), 1) + 2)
        except Exception:  # noqa: BLE001 - servers being down must not fail startup
            log.warning("MCP startup connect did not finish; will retry lazily")

    def stop(self) -> None:
        if self._loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._close_all(), self._loop).result(timeout=5)
        except Exception:  # noqa: BLE001 - best-effort shutdown
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._loop, self._thread = None, None

    async def _connect_all(self) -> None:
        for conn in self._conns:
            conn.last_attempt = time.monotonic()
            await self._connect(conn)

    async def _connect(self, conn: _ServerConn) -> None:
        conn.closed = asyncio.Event()
        ready: asyncio.Event = asyncio.Event()
        conn.task = asyncio.get_running_loop().create_task(self._server_task(conn, ready))
        try:
            await asyncio.wait_for(ready.wait(), timeout=_CONNECT_TIMEOUT_S)
        except TimeoutError:
            conn.closed.set()
            if not conn.warned:
                log.warning("MCP server %r: connect timed out", conn.config.name)
                conn.warned = True

    async def _server_task(self, conn: _ServerConn, ready: asyncio.Event) -> None:
        """Owns the connection for its lifetime so anyio scopes open/close in one task."""
        try:
            async with AsyncExitStack() as stack:
                session = await self._open_session(stack, conn.config)
                listed = await session.list_tools()
                deny = set(conn.config.tool_deny)
                conn.tools = [t for t in listed.tools if t.name not in deny]
                conn.name_map = {
                    _tool_name(conn.config.name, t.name): t.name for t in conn.tools
                }
                conn.session = session
                log.info("MCP server %r connected (%d tools)",
                         conn.config.name, len(conn.tools))
                ready.set()
                await conn.closed.wait()
        except Exception as e:  # noqa: BLE001 - a down server must not break the agent
            if not conn.warned:
                log.warning("MCP server %r unavailable: %s", conn.config.name, e)
                conn.warned = True
        finally:
            conn.session = None
            conn.name_map = {}
            ready.set()

    async def _open_session(self, stack: AsyncExitStack, cfg: McpServerConfig):
        import httpx
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import streamable_http_client

        if cfg.transport == "stdio":
            if not cfg.command:
                raise ValueError(f"MCP server {cfg.name!r}: stdio transport needs 'command'")
            params = StdioServerParameters(command=cfg.command, args=cfg.args,
                                           env=cfg.env or None)
            read, write = await stack.enter_async_context(stdio_client(params))
        else:
            if not cfg.url:
                raise ValueError(f"MCP server {cfg.name!r}: http transport needs 'url'")
            headers = {"Authorization": f"Bearer {cfg.auth_token}"} if cfg.auth_token else {}
            http = await stack.enter_async_context(httpx.AsyncClient(
                headers=headers, follow_redirects=True,
                timeout=httpx.Timeout(30, read=300),
            ))
            read, write, _ = await stack.enter_async_context(
                streamable_http_client(cfg.url, http_client=http)
            )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return session

    async def _close_all(self) -> None:
        for conn in self._conns:
            if conn.closed is not None:
                conn.closed.set()
            if conn.task is not None:
                try:
                    await asyncio.wait_for(conn.task, timeout=3)
                except (TimeoutError, asyncio.CancelledError):
                    conn.task.cancel()

    # ----- agent-facing (called from request threads) ------------------------------

    def _maybe_reconnect(self, conn: _ServerConn) -> None:
        now = time.monotonic()
        if conn.session is not None or now - conn.last_attempt < _RECONNECT_COOLDOWN_S:
            return
        with self._lock:
            if now - conn.last_attempt < _RECONNECT_COOLDOWN_S:
                return
            conn.last_attempt = now
        fut = asyncio.run_coroutine_threadsafe(self._connect(conn), self._loop)
        try:
            fut.result(timeout=_CONNECT_TIMEOUT_S + 1)
        except Exception:  # noqa: BLE001 - stays down until the next cooldown
            pass

    def tool_defs(self) -> list[dict]:
        """Neutral tool defs for every connected server, sorted for a stable prompt prefix."""
        if self._loop is None:
            return []
        defs: list[dict] = []
        for conn in self._conns:
            self._maybe_reconnect(conn)
            if conn.session is None:
                continue
            for t in conn.tools:
                defs.append({
                    "name": _tool_name(conn.config.name, t.name),
                    "description": f"[MCP:{conn.config.name}] {t.description or t.name}",
                    "parameters": t.inputSchema or {"type": "object", "properties": {}},
                })
        return sorted(defs, key=lambda d: d["name"])

    def call(self, name: str, args: dict) -> str:
        if self._loop is None:
            return f"error: MCP is not running (tool {name})"
        for conn in self._conns:
            target = conn.name_map.get(name)
            if target is None or conn.session is None:
                continue
            fut = asyncio.run_coroutine_threadsafe(
                conn.session.call_tool(target, args or {}), self._loop
            )
            try:
                result = fut.result(timeout=self._timeout)
            except FutureTimeoutError:
                fut.cancel()
                return f"error: MCP tool {name} timed out after {self._timeout}s"
            except Exception as e:  # noqa: BLE001 - report to the model, don't crash the loop
                return f"error: {e}"
            texts = [b.text for b in result.content if getattr(b, "text", None)]
            out = "\n".join(texts) or json.dumps(result.structuredContent or {}, default=str)
            if getattr(result, "isError", False):
                return f"error: {out or 'MCP tool failed'}"
            return out
        return f"error: unknown MCP tool {name}"


def build_manager(settings) -> McpToolManager | None:
    """Construct the manager from Settings; None when MCP is disabled/unconfigured."""
    if not settings.mcp_enabled:
        return None
    servers = parse_server_configs(settings.mcp_servers)
    if not servers:
        return None
    return McpToolManager(servers, tool_timeout_s=settings.mcp_tool_timeout_s)
