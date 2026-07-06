"""Conversation context builder: history windowing + a rolling summary, plus tool-result
replay — so the agent stays grounded without feeding an ever-growing transcript to the LLM.

The summary is persisted as an AiMessage(role="summary") row (no schema migration; excluded
from the conversation the UI shows). Summarization runs only past a threshold and only when a
provider is available; on any failure it degrades to plain truncation.
"""

from __future__ import annotations

from sqlalchemy.orm import Session
from upm_control_plane.models import AiMessage

SUMMARY_ROLE = "summary"


def _window(settings) -> int:
    return 8 if settings.compact_mode else 12


def _threshold(settings) -> int:
    return 10 if settings.compact_mode else 14


def _replay_suffix(actions: list | None) -> str:
    """A compact note of what tools an assistant turn ran, so the model remembers its own
    computed results across turns (they aren't otherwise replayed)."""
    parts: list[str] = []
    for a in actions or []:
        k = a.get("kind")
        if k == "sql":
            parts.append(f"sql→{len(a.get('rows', []))} rows")
        elif k == "table_profile":
            parts.append(f"profiled {(a.get('result') or {}).get('meta', {}).get('table', '?')}")
        elif k == "anomalies":
            parts.append("anomaly scan")
        elif k == "created_dashboard":
            parts.append("built a dashboard")
        elif k == "created_job":
            parts.append(f"created table {a.get('table', '?')}")
        elif k == "doc":
            parts.append(f"read doc '{a.get('title', '?')}'")
        elif k == "mcp":
            parts.append(f"mcp {a.get('tool', '?')}")
        elif k == "briefing":
            parts.append("briefing")
        elif k == "graph":
            parts.append("graph")
        elif k == "proposed_widget":
            parts.append("proposed a chart")
    if not parts:
        return ""
    return ("\n[tools used: " + " | ".join(parts[:6]) + "]")[:300]


def _summarize(provider, older: list[AiMessage], prev: AiMessage | None) -> str | None:
    convo = "\n".join(f"{m.role}: {(m.content or '')[:500]}" for m in older)
    prompt = (
        "Summarize this assistant conversation so far in 150 words or fewer. Keep table names, "
        "column names, concrete numbers, and any decisions or preferences. Be factual — no filler.\n\n"
    )
    if prev is not None and prev.content:
        prompt += f"Earlier summary to fold in:\n{prev.content}\n\n"
    prompt += f"Conversation:\n{convo}"
    try:
        res = provider.chat([{"role": "user", "text": prompt}], [])
        return (res.text or "").strip() or None
    except Exception:  # noqa: BLE001 - summary is best-effort; fall back to truncation
        return None


def build_agent_history(session: Session, provider, settings, conv_id: int) -> list[dict]:
    """Return the agent context: an optional summary preamble + the recent user/assistant
    turns (with tool-result replay). Persists/refreshes the rolling summary as a side effect."""
    rows = (
        session.query(AiMessage)
        .filter(AiMessage.conversation_id == conv_id)
        .order_by(AiMessage.id).all()
    )
    summary_row = next((m for m in rows if m.role == SUMMARY_ROLE), None)
    turns = [m for m in rows if m.role in ("user", "assistant")]
    window = _window(settings)

    context: list[dict] = []
    if len(turns) > _threshold(settings):
        older, recent = turns[:-window], turns[-window:]
        text = _summarize(provider, older, summary_row)
        if text:
            if summary_row is None:
                session.add(AiMessage(conversation_id=conv_id, role=SUMMARY_ROLE, content=text))
            else:
                summary_row.content = text
            session.flush()
            context.append({"role": "user",
                            "content": f"[Earlier conversation summary]\n{text}"})
    else:
        recent = turns
        if summary_row is not None and summary_row.content:
            context.append({"role": "user",
                            "content": f"[Earlier conversation summary]\n{summary_row.content}"})

    for m in recent:
        content = m.content or ""
        if m.role == "assistant" and m.actions:
            content += _replay_suffix(m.actions)
        context.append({"role": m.role, "content": content})
    return context
