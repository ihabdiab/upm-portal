"""GraphRAG knowledge layer.

Builds a small, meaningful knowledge graph from what the platform already knows:
  * sites / cells (entities) and the areas (region / governorate) they sit in — from DuckDB,
  * incidents — derived from the anomaly engine (so the graph reflects what's actually wrong),
  * docs — optional Markdown / Obsidian vault, with [[wikilinks]] and entity mentions.

Retrieval is structural + keyword (no external service, fully offline): search nodes, expand a
node's neighborhood (ego graph), or fetch a capped subgraph for visualization. The assistant uses
this to ground answers in the network's real relationships.
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path

import yaml
from sqlalchemy.orm import Session
from upm_control_plane.models import KgEdge, KgNode
from upm_sql_tools.identifiers import quote_ident

from upm_backend.config import Settings
from upm_backend.insights import _pick_metric, detect_anomalies

_DOC_CONTENT_CAP = 50_000

# Candidate column names, by role (case-insensitive, exact-then-contains).
_ENTITY_COLS = ("SITE", "SITE_ID", "CELL_ID", "CELL", "ENODEB", "GNODEB", "BTS")
_AREA_COLS = ("GOVERNORATE", "REGION", "AREA", "CLUSTER", "CITY", "ZONE")
_CELL_TABLES = ("cs_cell", "ps_cell", "hybrid_cs_cell", "hybrid_ps_cell")
_WIKILINK = re.compile(r"\[\[([^\]|#]+)")


def _find_col(cols: list[str], candidates: tuple[str, ...]) -> str | None:
    upper = {c.upper(): c for c in cols}
    for cand in candidates:
        if cand in upper:
            return upper[cand]
    for cand in candidates:
        for cu, original in upper.items():
            if cand in cu:
                return original
    return None


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).strip().lower()).strip("-")


def build_graph(gateway, session: Session, settings: Settings, docs_dir: str | None = None,
                *, entity_cap: int = 300) -> dict:
    """(Re)build the knowledge graph. Returns counts. Idempotent — wipes + rebuilds."""
    nodes: dict[str, dict] = {}
    edges: set[tuple[str, str, str]] = set()

    def add_node(nid: str, ntype: str, label: str, props: dict | None = None) -> str:
        if nid not in nodes:
            nodes[nid] = {"id": nid, "type": ntype, "label": label, "props": props or {}}
        return nid

    def add_edge(src: str, dst: str, rel: str) -> None:
        if src in nodes and dst in nodes and src != dst:
            edges.add((src, dst, rel))

    # --- locate the primary cell/KPI table + its entity/area columns -----------
    available = [t for t in _CELL_TABLES if gateway.table_exists(t)]
    cell_table = available[0] if available else None
    area_col = entity_col = metric = None
    if cell_table:
        cols = [c.name for c in gateway.table_columns(cell_table)]
        entity_col = _find_col(cols, _ENTITY_COLS)
        area_col = _find_col(cols, _AREA_COLS)
        metric = _pick_metric([(c.name, c.type) for c in gateway.table_columns(cell_table)])

    # --- optional site coordinates from a `sites` table -----------------------
    site_meta: dict[str, dict] = {}
    if gateway.table_exists("sites"):
        scols = [c.name for c in gateway.table_columns("sites")]
        sid = _find_col(scols, ("SITE_ID", "SITE"))
        lat = _find_col(scols, ("LATITUDE", "LAT"))
        lon = _find_col(scols, ("LONGITUDE", "LON", "LONG"))
        sgov = _find_col(scols, _AREA_COLS)
        if sid:
            sel = [f"{quote_ident(sid)} AS sid"]
            if lat:
                sel.append(f"{quote_ident(lat)} AS lat")
            if lon:
                sel.append(f"{quote_ident(lon)} AS lon")
            if sgov:
                sel.append(f"{quote_ident(sgov)} AS gov")
            _, rows = gateway.execute_read(
                f"SELECT {', '.join(sel)} FROM sites WHERE {quote_ident(sid)} IS NOT NULL", [])
            for r in rows:
                site_meta[str(r["sid"])] = {
                    "lat": r.get("lat"), "lon": r.get("lon"), "gov": r.get("gov")}

    # --- entities (sites/cells) + areas, from the cell table ------------------
    if cell_table and entity_col:
        qe = quote_ident(entity_col)
        qa = quote_ident(area_col) if area_col else None
        sel = f"{qe} AS e, count(*) AS n" + (f", any_value({qa}) AS a" if qa else "")
        _, rows = gateway.execute_read(
            f"SELECT {sel} FROM {quote_ident(cell_table)} WHERE {qe} IS NOT NULL "
            f"GROUP BY 1 ORDER BY n DESC LIMIT {int(entity_cap)}", [])
        is_site = entity_col.upper() in ("SITE", "SITE_ID")
        ntype = "site" if is_site else "cell"
        for r in rows:
            ekey = str(r["e"])
            meta = site_meta.get(ekey, {})
            nid = add_node(f"{ntype}:{ekey}", ntype, f"{ntype.title()} {ekey}",
                           {"count": int(r["n"]), **{k: v for k, v in meta.items() if v is not None}})
            area_val = r.get("a") if qa else meta.get("gov")
            if area_val:
                aid = add_node(f"area:{_slug(area_val)}", "area", str(area_val))
                add_edge(nid, aid, "in")

    # --- incidents from anomalies (the graph reflects what's actually wrong) ---
    if cell_table and area_col and metric:
        try:
            res = detect_anomalies(gateway, cell_table, metric, area_col, agg="sum")
        except Exception:  # noqa: BLE001
            res = {"anomalies": []}
        for an in res.get("anomalies", []):
            akey = str(an["key"])
            aid = add_node(f"area:{_slug(akey)}", "area", akey)
            iid = add_node(
                f"incident:{cell_table}:{_slug(area_col)}:{_slug(akey)}", "incident",
                f"{an['direction'].title()} {metric} in {akey}",
                {"metric": metric, "value": an["value"], "score": an["score"],
                 "direction": an["direction"], "table": cell_table})
            add_edge(iid, aid, "affects")

    # --- docs (Markdown / Obsidian) -------------------------------------------
    docs_added = 0
    if docs_dir and Path(docs_dir).is_dir():
        docs_added = _ingest_docs(Path(docs_dir), nodes, add_node, add_edge)

    # --- persist (wipe + rebuild) ---------------------------------------------
    session.query(KgEdge).delete()
    session.query(KgNode).delete()
    session.flush()
    for n in nodes.values():
        session.add(KgNode(id=n["id"], type=n["type"], label=n["label"], props=n["props"]))
    for src, dst, rel in edges:
        session.add(KgEdge(src=src, dst=dst, rel=rel))
    session.flush()

    by_type: dict[str, int] = {}
    for n in nodes.values():
        by_type[n["type"]] = by_type.get(n["type"], 0) + 1
    return {"nodes": len(nodes), "edges": len(edges), "by_type": by_type,
            "cell_table": cell_table, "entity_col": entity_col, "area_col": area_col,
            "docs": docs_added}


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a leading YAML `---` frontmatter block from the body. Returns ({}, text) when
    absent or unparseable (so ingestion never fails on a malformed note)."""
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}, text
    return (meta if isinstance(meta, dict) else {}), m.group(2)


def _as_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [t.strip() for t in v.split(",") if t.strip()]
    if isinstance(v, (list, tuple)):
        return [str(t).strip() for t in v if str(t).strip()]
    return [str(v).strip()]


def _ingest_docs(root: Path, nodes: dict, add_node, add_edge) -> int:
    """Markdown/Obsidian vault -> doc nodes (content, tags, excerpt in props) +
    [[wikilink]] edges + entity-mention edges. Honors frontmatter title/aliases/tags."""
    files = sorted(root.rglob("*.md"))
    label_index = {n["label"].lower(): nid for nid, n in nodes.items()
                   if n["type"] in ("site", "area") and len(n["label"]) >= 3}
    title_to_id: dict[str, str] = {}
    bodies: dict[str, str] = {}

    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        meta, body = _parse_frontmatter(text)
        rel = f.relative_to(root).with_suffix("").as_posix()
        h1 = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        title = str(meta.get("title") or (h1.group(1).strip() if h1 else f.stem))
        tags = _as_list(meta.get("tags"))
        excerpt = re.sub(r"^#.*$", "", body, count=1, flags=re.MULTILINE).strip()[:300]
        nid = add_node(f"doc:{rel}", "doc", title[:400], {
            "path": rel, "tags": tags, "excerpt": excerpt,
            "content": body[:_DOC_CONTENT_CAP],
        })
        for alias in [title, f.stem, *_as_list(meta.get("aliases"))]:
            if alias:
                title_to_id[alias.lower()] = nid
        bodies[nid] = body

    for nid, body in bodies.items():
        for target in _WIKILINK.findall(body):
            tid = title_to_id.get(target.strip().lower())
            if tid and tid != nid:
                add_edge(nid, tid, "links")
        low = body.lower()
        for label, ent_id in label_index.items():
            if re.search(rf"\b{re.escape(label)}\b", low):
                add_edge(nid, ent_id, "mentions")
    return len(bodies)


# ----- retrieval -------------------------------------------------------------

def _node_dict(n: KgNode) -> dict:
    return {"id": n.id, "type": n.type, "label": n.label, "props": n.props}


def search(session: Session, q: str, limit: int = 20) -> list[dict]:
    like = f"%{q.lower()}%"
    from sqlalchemy import func, or_
    rows = (
        session.query(KgNode)
        .filter(or_(func.lower(KgNode.label).like(like), func.lower(KgNode.id).like(like)))
        .limit(limit).all()
    )
    return [_node_dict(n) for n in rows]


def ego(session: Session, node_id: str, depth: int = 1, max_nodes: int = 120) -> dict:
    """The neighborhood around a node up to `depth` hops (undirected traversal)."""
    seen = {node_id}
    frontier = deque([(node_id, 0)])
    edge_keys: set[tuple[str, str, str]] = set()
    while frontier:
        cur, d = frontier.popleft()
        if d >= depth or len(seen) >= max_nodes:
            continue
        adj = session.query(KgEdge).filter((KgEdge.src == cur) | (KgEdge.dst == cur)).all()
        for e in adj:
            edge_keys.add((e.src, e.dst, e.rel))
            for nbr in (e.src, e.dst):
                if nbr not in seen and len(seen) < max_nodes:
                    seen.add(nbr)
                    frontier.append((nbr, d + 1))
    node_rows = session.query(KgNode).filter(KgNode.id.in_(seen)).all()
    present = {n.id for n in node_rows}
    return {
        "nodes": [_node_dict(n) for n in node_rows],
        "edges": [{"src": s, "dst": t, "rel": r} for (s, t, r) in edge_keys
                  if s in present and t in present],
        "root": node_id,
    }


def subgraph(session: Session, max_nodes: int = 200) -> dict:
    """A capped graph for visualization — prioritizes incidents, areas, docs, then entities."""
    order = {"incident": 0, "area": 1, "doc": 2, "site": 3, "cell": 4}
    all_nodes = session.query(KgNode).all()
    all_nodes.sort(key=lambda n: order.get(n.type, 9))
    chosen = all_nodes[:max_nodes]
    ids = {n.id for n in chosen}
    edges = session.query(KgEdge).all()
    return {
        "nodes": [_node_dict(n) for n in chosen],
        "edges": [{"src": e.src, "dst": e.dst, "rel": e.rel} for e in edges
                  if e.src in ids and e.dst in ids],
        "truncated": len(all_nodes) > len(chosen),
    }


def stats(session: Session) -> dict:
    from sqlalchemy import func
    by_type = dict(session.query(KgNode.type, func.count()).group_by(KgNode.type).all())
    return {"nodes": session.query(KgNode).count(), "edges": session.query(KgEdge).count(),
            "by_type": by_type}


# ----- documents (Obsidian vault) --------------------------------------------

def doc_get(session: Session, node_id: str) -> dict | None:
    """Full doc node (with content/tags in props), or None if it isn't a doc."""
    n = session.get(KgNode, node_id)
    if n is None or n.type != "doc":
        return None
    return _node_dict(n)


def doc_search(session: Session, q: str, limit: int = 8) -> list[dict]:
    """Search doc nodes by title/body and return a snippet around the first match. Simple
    substring scan — fine at vault scale (hundreds of notes); no external FTS engine."""
    ql = q.strip().lower()
    if not ql:
        return []
    results: list[dict] = []
    for n in session.query(KgNode).filter(KgNode.type == "doc").all():
        props = n.props or {}
        content = str(props.get("content") or "")
        idx = content.lower().find(ql)
        title_hit = ql in n.label.lower()
        if idx < 0 and not title_hit:
            continue
        if idx >= 0:
            start, end = max(0, idx - 120), min(len(content), idx + len(ql) + 120)
            snippet = (("…" if start else "") + content[start:end].strip()
                       + ("…" if end < len(content) else ""))
        else:
            snippet = str(props.get("excerpt") or content[:200]).strip()
        results.append({
            "id": n.id, "title": n.label, "path": props.get("path"),
            "tags": props.get("tags") or [], "snippet": snippet,
            "score": 0 if title_hit else 1,  # title matches rank first
        })
    results.sort(key=lambda r: r["score"])
    return results[:limit]
