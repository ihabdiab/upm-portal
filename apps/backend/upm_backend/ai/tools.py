"""Tools the assistant may call. All read paths are SELECT-only + capped; the two "save"
tools require the matching capability and go through the normal job/dashboard creation
(never a raw write to DuckDB). Every executed tool is auditable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session
from upm_control_plane.models import AiMemory, Dashboard, TableRegistry
from upm_sql_tools.validate import SqlValidationError, assert_select_only

from upm_backend.audit import record_audit
from upm_backend.config import Settings
from upm_backend.deps import UserContext

TOOL_DEFS: list[dict] = [
    {
        "name": "list_tables",
        "description": "List the DuckDB tables available to query (name, row count, freshness).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_table",
        "description": "Get the columns and types of one table.",
        "parameters": {
            "type": "object",
            "properties": {"table": {"type": "string"}},
            "required": ["table"],
        },
    },
    {
        "name": "profile_table",
        "description": "Explain what is IN a table: returns its row count, freshness, and "
                       "PER-COLUMN statistics (type, distinct/unique count, null %, min, max, "
                       "average) plus a few sample rows — all in one call. Use this whenever the "
                       "user asks what a table contains, what a column means, or to summarize, "
                       "describe, or explain a dataset. Prefer this over describe_table for "
                       "'tell me about <table>' questions.",
        "parameters": {
            "type": "object",
            "properties": {"table": {"type": "string"}},
            "required": ["table"],
        },
    },
    {
        "name": "run_readonly_sql",
        "description": "Run a single read-only DuckDB SELECT over the available tables and return rows.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "a single SELECT statement"}},
            "required": ["sql"],
        },
    },
    {
        "name": "detect_anomalies",
        "description": "Find outliers in a table: aggregate a numeric metric by a categorical "
                       "dimension and flag groups whose value deviates far from the rest (robust "
                       "z-score). Use for 'which regions/cells are abnormal on <metric>'.",
        "parameters": {
            "type": "object",
            "properties": {
                "table": {"type": "string"},
                "metric": {"type": "string", "description": "numeric column to aggregate"},
                "dimension": {"type": "string", "description": "categorical column to group by"},
                "agg": {"type": "string", "description": "sum|avg|max|min|count (default sum)"},
            },
            "required": ["table", "metric", "dimension"],
        },
    },
    {
        "name": "get_briefing",
        "description": "Get a proactive operational briefing: stale tables, recent job failures, "
                       "and the biggest anomalies across the available tables. Use when the user "
                       "asks 'what's new', 'brief me', 'anything wrong', or to greet proactively.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "graph_search",
        "description": "Search the knowledge graph for entities (sites, cells, areas, incidents, "
                       "docs) by name/keyword. Use to find a node before exploring its relationships.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "graph_neighbors",
        "description": "Expand a knowledge-graph node's neighborhood (related sites, areas, "
                       "incidents, docs) up to a few hops. Use to explain how things connect, e.g. "
                       "'what is affected in <area>' or 'what do we know about <site>'.",
        "parameters": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string", "description": "a node id from graph_search"},
                "depth": {"type": "integer", "description": "1-3 hops (default 1)"},
            },
            "required": ["node_id"],
        },
    },
    {
        "name": "search_docs",
        "description": "Search the knowledge base (ingested Obsidian/Markdown vault: runbooks, "
                       "policies, site/area notes, the platform's own ops journal) for relevant "
                       "documents. Returns titles, node ids, and matching snippets. Use for "
                       "'what's our policy on…', 'the escalation runbook', 'notes about <area>'.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "read_doc",
        "description": "Read the full text of a knowledge-base document by its node id (from "
                       "search_docs, e.g. 'doc:runbooks/escalation'). Cite the document title "
                       "in your answer.",
        "parameters": {
            "type": "object",
            "properties": {"node_id": {"type": "string"}},
            "required": ["node_id"],
        },
    },
    {
        "name": "propose_chart",
        "description": "Propose a dashboard widget (chart) spec for the user to review; does not save.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "type": {"type": "string", "description": "line|bar|area|pie|scatter|kpi|table"},
                "table": {"type": "string"},
                "query": {"type": "object", "description": "structured query (aggregations/groupBy/...)"},
                "viz": {"type": "object"},
            },
            "required": ["type", "table", "query"],
        },
    },
    {
        "name": "remember",
        "description": "Save a durable fact or preference about THIS user to recall in future "
                       "chats (e.g. their name, the KPIs/regions they care about, default chart "
                       "style). Use when the user shares a lasting preference or asks you to remember.",
        "parameters": {
            "type": "object",
            "properties": {"fact": {"type": "string", "description": "a concise fact to remember"}},
            "required": ["fact"],
        },
    },
    {
        "name": "create_transform_job",
        "description": "Create + run a DuckDB transform job that materializes a new table from a SELECT.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "sql": {"type": "string"},
                "target_table": {"type": "string"},
            },
            "required": ["sql", "target_table"],
        },
    },
    {
        "name": "create_dashboard",
        "description": "Create a dashboard with widgets in a project the user can access.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "project_id": {"type": "integer"},
                "widgets": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["name", "project_id", "widgets"],
        },
    },
]


@dataclass
class ToolContext:
    ctx: UserContext
    session: Session
    services: Any
    settings: Settings
    actions: list[dict]  # structured results surfaced to the UI


def _visible_tables(session: Session) -> list[TableRegistry]:
    return (
        session.query(TableRegistry)
        .filter(TableRegistry.is_visible.is_(True))
        .order_by(TableRegistry.table_name)
        .all()
    )


def execute_tool(name: str, args: dict, tc: ToolContext) -> str:
    """Execute a tool; return a compact string for the model. Side data goes to tc.actions."""
    try:
        if name.startswith("mcp_") and tc.services.mcp is not None:
            out = tc.services.mcp.call(name, args)
            tc.actions.append({"kind": "mcp", "tool": name, "content": out[:4000]})
            cap = tc.settings.llm_tool_result_max_chars
            return out if len(out) <= cap else out[:cap] + "…[truncated]"

        if name == "list_tables":
            rows = [{"table": r.table_name, "rows": r.row_count,
                     "fresh_at": str(r.last_load_succeeded_at)} for r in _visible_tables(tc.session)]
            return json.dumps(rows)

        if name == "describe_table":
            table = args.get("table", "")
            if tc.session.get(TableRegistry, table) is None:
                return f"error: unknown table {table!r}"
            cols = tc.services.gateway.table_columns(table)
            return json.dumps([{"name": c.name, "type": c.type} for c in cols])

        if name == "profile_table":
            table = args.get("table", "")
            reg = tc.session.get(TableRegistry, table)
            if reg is None:
                return f"error: unknown table {table!r}"
            prof = tc.services.gateway.profile_table(table)
            cols = [
                {"name": s.get("column_name"), "type": s.get("column_type"),
                 "distinct": s.get("approx_unique"), "null_pct": s.get("null_percentage"),
                 "min": s.get("min"), "max": s.get("max"), "avg": s.get("avg")}
                for s in prof["columns"]
            ]
            meta = {
                "table": reg.table_name, "row_count": reg.row_count, "columns": len(cols),
                "fresh_at": str(reg.last_load_succeeded_at), "status": reg.last_load_status,
                "version": reg.table_version,
            }
            result = jsonable_encoder({
                "meta": meta, "columns": cols, "sample_rows": prof["sample_rows"][:5],
            })
            tc.actions.append({"kind": "table_profile", "result": result})
            # Keep the model payload compact: full column stats, only a couple of sample rows.
            return json.dumps({**result, "sample_rows": result["sample_rows"][:2]})

        if name == "run_readonly_sql":
            sql = args.get("sql", "")
            try:
                assert_select_only(sql, dialect=tc.services.gateway.dialect)
            except SqlValidationError as e:
                return f"error: {e}"
            cap = tc.settings.llm_sql_row_cap
            try:
                cols, rows = tc.services.gateway.execute_read(f"SELECT * FROM ({sql}) LIMIT {cap}", [])
            except Exception as e:  # noqa: BLE001
                return f"error running sql: {e}"
            rows = jsonable_encoder(rows)
            tc.actions.append({"kind": "sql", "sql": sql, "columns": cols, "rows": rows[:200]})
            preview = rows[:30]
            return json.dumps({
                "columns": cols, "row_count": len(rows), "rows_shown": len(preview),
                "truncated": len(preview) < len(rows), "rows": preview,
            })

        if name == "detect_anomalies":
            from upm_backend.insights import detect_anomalies
            table = args.get("table", "")
            if tc.session.get(TableRegistry, table) is None:
                return f"error: unknown table {table!r}"
            try:
                res = detect_anomalies(
                    tc.services.gateway, table, args.get("metric", ""),
                    args.get("dimension", ""), agg=args.get("agg", "sum"),
                )
            except Exception as e:  # noqa: BLE001
                return f"error: {e}"
            tc.actions.append({"kind": "anomalies", "result": jsonable_encoder(res)})
            return json.dumps(jsonable_encoder({
                "table": res["table"], "metric": res["metric"], "dimension": res["dimension"],
                "method": res["stats"].get("method"), "groups": res["groups"],
                "anomalies": res["anomalies"][:15],
            }))

        if name == "get_briefing":
            from upm_backend.insights import briefing
            res = briefing(tc.services.gateway, tc.session, tc.settings)
            tc.actions.append({"kind": "briefing", "result": jsonable_encoder(res)})
            return json.dumps(jsonable_encoder({
                "stale": res["stale"], "failures": [f["job"] for f in res["failures"]],
                "lines": res["lines"],
            }))

        if name == "graph_search":
            from upm_backend.kg import search as kg_search
            results = kg_search(tc.session, args.get("query", ""))
            return json.dumps(jsonable_encoder(results))

        if name == "graph_neighbors":
            from upm_control_plane.models import KgNode

            from upm_backend.kg import ego
            node_id = args.get("node_id", "")
            if tc.session.get(KgNode, node_id) is None:
                return f"error: unknown node {node_id!r}"
            depth = int(args.get("depth") or 1)
            res = ego(tc.session, node_id, depth=max(1, min(depth, 3)))
            tc.actions.append({"kind": "graph", "result": jsonable_encoder(res)})
            return json.dumps(jsonable_encoder({
                "root": res["root"],
                "nodes": [{"id": n["id"], "type": n["type"], "label": n["label"]}
                          for n in res["nodes"]],
                "edges": res["edges"],
            }))

        if name == "search_docs":
            from upm_backend.kg import doc_search
            results = doc_search(tc.session, args.get("query", ""), limit=5)
            return json.dumps([
                {"node_id": r["id"], "title": r["title"], "tags": r["tags"],
                 "snippet": r["snippet"]}
                for r in results
            ])

        if name == "read_doc":
            from upm_backend.kg import doc_get
            node_id = args.get("node_id", "")
            doc = doc_get(tc.session, node_id)
            if doc is None:
                return f"error: unknown doc {node_id!r}"
            props = doc.get("props") or {}
            content = str(props.get("content") or "")
            cap = tc.settings.llm_tool_result_max_chars
            tc.actions.append({
                "kind": "doc", "node_id": node_id, "title": doc["label"],
                "excerpt": props.get("excerpt"), "content": content[:4000],
            })
            return json.dumps({"title": doc["label"], "path": props.get("path"),
                               "content": content[:cap]})

        if name == "propose_chart":
            widget = {
                "id": f"ai_{len(tc.actions)}",
                "type": args.get("type", "bar"),
                "title": args.get("title", "AI chart"),
                "source": {"table": args["table"]},
                "query": {**args.get("query", {}), "table": args["table"]},
                "viz": args.get("viz", {}),
                "grid": {"x": 0, "y": 0, "w": 6, "h": 6},
            }
            tc.actions.append({"kind": "proposed_widget", "widget": widget})
            return "proposed a chart for the user to review"

        if name == "remember":
            fact = (args.get("fact") or "").strip()
            if not fact:
                return "error: empty fact"
            norm = fact.lower()
            existing = (
                tc.session.query(AiMemory)
                .filter(AiMemory.user_id == tc.ctx.user.id).all()
            )
            if any((m.content or "").strip().lower() == norm for m in existing):
                tc.actions.append({"kind": "remembered", "content": fact})
                return "already in long-term memory"
            tc.session.add(AiMemory(user_id=tc.ctx.user.id, content=fact[:1000]))
            tc.session.flush()
            # Keep only the 100 newest memories so the store (and the prompt) stays bounded.
            overflow = (
                tc.session.query(AiMemory)
                .filter(AiMemory.user_id == tc.ctx.user.id)
                .order_by(AiMemory.created_at.desc()).all()[100:]
            )
            for old in overflow:
                tc.session.delete(old)
            tc.actions.append({"kind": "remembered", "content": fact})
            return "saved to long-term memory"

        if name == "create_transform_job":
            if "job:author" not in tc.ctx.capabilities:
                return "error: you lack the job:author capability"
            from upm_backend.realdata import create_duckdb_query_job
            try:
                assert_select_only(args["sql"], dialect=tc.services.gateway.dialect)
            except SqlValidationError as e:
                return f"error: {e}"
            target = args["target_table"]
            job_id = create_duckdb_query_job(
                tc.session, name=args.get("name") or f"ai_{target}",
                sql=args["sql"], target_table=target, created_by=tc.ctx.user.id,
            )
            tc.session.commit()
            result = tc.services.job_runner.run(job_id)
            record_audit(tc.session, actor_id=tc.ctx.user.id, action="ai_create",
                         entity_type="job_config", entity_id=job_id)
            tc.actions.append({"kind": "created_job", "job_id": job_id, "table": target})
            return f"created + ran transform job -> table {target!r}: {json.dumps(result, default=str)}"

        if name == "create_dashboard":
            if "dashboard:author" not in tc.ctx.capabilities:
                return "error: you lack the dashboard:author capability"
            pid = int(args["project_id"])
            if not tc.ctx.is_admin and pid not in tc.ctx.memberships:
                return "error: no access to that project"
            definition = {"version": 1, "layout": {"cols": 12, "rowHeight": 40},
                          "widgets": args.get("widgets", [])}
            dash = Dashboard(project_id=pid, name=args.get("name", "AI dashboard"),
                             definition=definition, version=1, created_by=tc.ctx.user.id)
            tc.session.add(dash)
            tc.session.flush()
            record_audit(tc.session, actor_id=tc.ctx.user.id, action="ai_create",
                         entity_type="dashboard", entity_id=dash.id)
            tc.actions.append({"kind": "created_dashboard", "dashboard_id": dash.id,
                               "project_id": pid})
            return f"created dashboard {dash.id} in project {pid}"

        return f"error: unknown tool {name}"
    except Exception as e:  # noqa: BLE001 - never crash the loop; report to the model
        return f"error: {e}"
