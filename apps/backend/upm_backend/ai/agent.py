"""The tool-calling loop: feed the model the user's message + tools, execute any tool calls
server-side (guarded), loop until it answers or hits the step cap."""

from __future__ import annotations

from sqlalchemy.orm import Session
from upm_control_plane.models import AiMemory, TableRegistry

from upm_backend.ai.providers import LLMResult, ToolCall
from upm_backend.ai.tools import TOOL_DEFS, ToolContext, execute_tool


def build_system_prompt(session: Session, tc: ToolContext) -> str:
    tables = [
        r.table_name for r in session.query(TableRegistry)
        .filter(TableRegistry.is_visible.is_(True)).order_by(TableRegistry.table_name).all()
    ]
    projects = [f"{pid} ({role})" for pid, role in tc.ctx.memberships.items()]
    memories = [
        m.content for m in session.query(AiMemory)
        .filter(AiMemory.user_id == tc.ctx.user.id)
        .order_by(AiMemory.created_at.desc()).limit(40).all()
    ]
    mem_block = (
        "\nLong-term memory about this user (use it; keep it in mind):\n- "
        + "\n- ".join(memories)
        if memories else ""
    )
    return (
        "You are the UPM data assistant for a telecom KPI platform. You help users explore data "
        "and build dashboards. You can ONLY read data via SELECT queries through your tools — never "
        "claim a number you didn't get from run_readonly_sql.\n"
        f"You are speaking with {tc.ctx.user.full_name or tc.ctx.user.email}.\n"
        f"Available DuckDB tables: {', '.join(tables) or '(none yet)'}.\n"
        f"The user's projects (id/role): {', '.join(projects) or '(none)'}.\n"
        "Workflow: use describe_table to learn columns, run_readonly_sql to get real results, then "
        "answer concisely. To visualize, call propose_chart (the user reviews it). To materialize a "
        "derived table call create_transform_job; to build a dashboard call create_dashboard with one "
        "of the user's project ids. When the user shares a lasting preference (favorite KPIs, regions, "
        "their name, default chart style), call remember to persist it. Quote identifiers with double "
        "quotes. Keep answers short and conversational (they may be read aloud)."
        + mem_block
    )


def run_agent(provider, tc: ToolContext, history: list[dict], user_msg: str, max_steps: int) -> dict:
    messages: list[dict] = [{"role": "system", "text": build_system_prompt(tc.session, tc)}]
    for m in history:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "text": m["content"]})
    messages.append({"role": "user", "text": user_msg})

    for _ in range(max_steps):
        res = provider.chat(messages, TOOL_DEFS)
        if not res.tool_calls:
            return {"reply": res.text or "", "actions": tc.actions}
        messages.append({"role": "assistant", "text": res.text, "tool_calls": res.tool_calls})
        for call in res.tool_calls:
            content = execute_tool(call.name, call.args, tc)
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                             "content": content})

    # Out of steps: ask once more with no further tool use expected.
    final = provider.chat(messages, TOOL_DEFS)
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

    messages: list[dict] = [{"role": "system", "text": build_system_prompt(tc.session, tc)}]
    for m in history:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "text": m["content"]})
    messages.append({"role": "user", "text": user_msg})

    for _ in range(max_steps):
        streamed: list[str] = []
        result: LLMResult | None = None
        for kind, payload in provider.stream(messages, TOOL_DEFS):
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
