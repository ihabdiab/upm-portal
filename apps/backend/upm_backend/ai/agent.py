"""The tool-calling loop: feed the model the user's message + tools, execute any tool calls
server-side (guarded), loop until it answers or hits the step cap."""

import re

from sqlalchemy.orm import Session
from upm_control_plane.models import AiMemory, TableRegistry

from upm_backend.ai.providers import LLMResult, ToolCall
from upm_backend.ai.tools import TOOL_DEFS, ToolContext, execute_tool

# The minimal tool set a small local model can drive reliably (compact mode).
_COMPACT_TOOLS = {
    "list_tables", "profile_table", "run_readonly_sql", "get_briefing",
    "search_docs", "propose_chart", "remember",
}


def _tool_defs(tc: ToolContext) -> list[dict]:
    """Native tools (+ MCP when enabled and the user holds ai:mcp). Compact mode trims to a
    core 7 so a small model isn't overwhelmed. MCP defs are sorted by name so the tool list —
    and with it the Anthropic prompt-cache prefix — stays deterministic."""
    if tc.settings.compact_mode:
        return [t for t in TOOL_DEFS if t["name"] in _COMPACT_TOOLS]
    defs = list(TOOL_DEFS)
    if (
        tc.settings.mcp_enabled
        and tc.services.mcp is not None
        and "ai:mcp" in tc.ctx.capabilities
    ):
        defs.extend(tc.services.mcp.tool_defs())
    return defs


def _relevant_memories(session: Session, tc: ToolContext, user_msg: str) -> list[str]:
    """Newest-first, but memories that share a keyword with the current message rank first.
    Capped tighter in compact mode."""
    rows = (
        session.query(AiMemory)
        .filter(AiMemory.user_id == tc.ctx.user.id)
        .order_by(AiMemory.created_at.desc()).all()
    )
    cap = 8 if tc.settings.compact_mode else 15
    tokens = {t for t in re.findall(r"[a-z0-9]{4,}", user_msg.lower())}

    def rank(m: AiMemory) -> int:
        low = (m.content or "").lower()
        return 0 if any(t in low for t in tokens) else 1

    return [m.content for m in sorted(rows, key=rank)][:cap]  # stable sort keeps newest-first


def build_system_prompt(session: Session, tc: ToolContext, user_msg: str = "") -> str:
    table_rows = (
        session.query(TableRegistry)
        .filter(TableRegistry.is_visible.is_(True)).order_by(TableRegistry.table_name).all()
    )
    tables = [f"{r.table_name} ({r.row_count} rows)" for r in table_rows]
    projects = [f"{pid} ({role})" for pid, role in tc.ctx.memberships.items()]
    memories = _relevant_memories(session, tc, user_msg)
    mem_block = (
        "\nLong-term memory about this user (use it; keep it in mind):\n- "
        + "\n- ".join(memories)
        if memories else ""
    )
    dialect = getattr(tc.services.gateway, "dialect", "duckdb")
    compact = tc.settings.compact_mode
    mcp_live = (
        not compact and tc.settings.mcp_enabled and tc.services.mcp is not None
        and "ai:mcp" in tc.ctx.capabilities and tc.services.mcp.tool_defs()
    )
    mcp_block = (
        "\nExternal tools prefixed mcp_<server>_ are available. Prefer the native tools "
        "(list_tables, describe_table, profile_table, run_readonly_sql) for the platform's own "
        "tables — they are validated, capped, and render result cards for the user. Use MCP "
        "tools only for data the native tools cannot reach."
        if mcp_live else ""
    )
    if compact:
        workflow = (
            "Workflow: list_tables to see tables; profile_table to describe one; run_readonly_sql "
            "for real numbers (SELECT only); get_briefing for what's wrong; search_docs for "
            "policy/runbooks; propose_chart to visualize. Use as few tool calls as possible, then "
            "answer briefly."
        )
    else:
        workflow = (
            "Workflow: to EXPLAIN what a table contains (its columns, value ranges, distinct counts, "
            "null rates, freshness) call profile_table — one call returns per-column stats and sample "
            "rows, so you can describe the dataset thoroughly. Use describe_table for just "
            "columns/types, and run_readonly_sql to get real results, then answer concisely. To "
            "visualize, call propose_chart (the user reviews it). To materialize a derived table call "
            "create_transform_job; to build a dashboard call create_dashboard with one of the user's "
            "project ids. For policy/context/runbook questions (escalation, maintenance, what a "
            "site/area is known for), call search_docs then read_doc and cite the doc title. When the "
            "user shares a lasting preference (favorite KPIs, regions, their name, default chart "
            "style), call remember to persist it."
        )
    return (
        # Static instructions first, volatile content (catalog, projects, memories) last —
        # keeps the Anthropic prompt-cache prefix as stable as possible.
        "You are the UPM data assistant for a telecom KPI platform. You help users explore data "
        "and build dashboards. You can ONLY read data via SELECT queries through your tools — never "
        "claim a number you didn't get from run_readonly_sql.\n"
        f"The analytics engine is {dialect}; write {dialect}-dialect SQL in run_readonly_sql.\n"
        + workflow
        + " Quote identifiers with double quotes. Keep answers short and conversational (they may "
        "be read aloud)."
        + mcp_block
        + f"\nYou are speaking with {tc.ctx.user.full_name or tc.ctx.user.email}.\n"
        f"Available tables: {', '.join(tables) or '(none yet)'}.\n"
        f"The user's projects (id/role): {', '.join(projects) or '(none)'}."
        + mem_block
    )


def run_agent(provider, tc: ToolContext, history: list[dict], user_msg: str, max_steps: int) -> dict:
    messages: list[dict] = [{"role": "system", "text": build_system_prompt(tc.session, tc, user_msg)}]
    for m in history:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "text": m["content"]})
    messages.append({"role": "user", "text": user_msg})

    tools = _tool_defs(tc)
    for _ in range(max_steps):
        res = provider.chat(messages, tools)
        if not res.tool_calls:
            return {"reply": res.text or "", "actions": tc.actions}
        messages.append({"role": "assistant", "text": res.text, "tool_calls": res.tool_calls})
        for call in res.tool_calls:
            content = execute_tool(call.name, call.args, tc)
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                             "content": content})

    # Out of steps: ask once more with no further tool use expected.
    final = provider.chat(messages, tools)
    return {"reply": final.text or "(reached the step limit)", "actions": tc.actions}


def run_agent_stream(provider, tc: ToolContext, history: list[dict], user_msg: str, max_steps: int):
    """Generator: yields ('token', str) as the final answer streams, then ('done', {reply,
    actions}). Tool turns aren't streamed (tools run server-side); their text is skipped.
    Falls back to chunking when the provider can't stream (e.g. mock/anthropic)."""
    if not hasattr(provider, "stream"):
        result = run_agent(provider, tc, history, user_msg, max_steps)
        for word in (result["reply"] or "").split(" "):
            yield ("token", word + " ")
        yield ("done", result)
        return

    messages: list[dict] = [{"role": "system", "text": build_system_prompt(tc.session, tc, user_msg)}]
    for m in history:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "text": m["content"]})
    messages.append({"role": "user", "text": user_msg})

    tools = _tool_defs(tc)
    for _ in range(max_steps):
        streamed: list[str] = []
        result: LLMResult | None = None
        for kind, payload in provider.stream(messages, tools):
            if kind == "text":
                streamed.append(payload)
                yield ("token", payload)
            elif kind == "final":
                result = payload
        if result is None or not result.tool_calls:
            reply = (result.text if result else None) or "".join(streamed)
            yield ("done", {"reply": reply, "actions": tc.actions})
            return
        # Tool turn: discard any partial streamed text, execute tools, loop.
        messages.append({"role": "assistant", "text": result.text, "tool_calls": result.tool_calls})
        for call in result.tool_calls:
            content = execute_tool(call.name, call.args, tc)
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                             "content": content})

    yield ("done", {"reply": "(reached the step limit)", "actions": tc.actions})


__all__ = ["run_agent", "run_agent_stream", "build_system_prompt", "ToolCall"]
