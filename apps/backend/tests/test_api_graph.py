"""GraphRAG: build the knowledge graph from demo data, then search / subgraph / ego, plus
Markdown doc ingestion (wikilinks) and the author-only build guard.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'control.sqlite3'}")
    monkeypatch.setenv("UPM_DUCKDB_PATH", str(tmp_path / "analytics.duckdb"))
    monkeypatch.setenv("UPM_LANDING_DIR", str(tmp_path / "landing"))
    monkeypatch.delenv("UPM_REDIS_URL", raising=False)

    from upm_backend.config import get_settings
    from upm_control_plane import reset_engine, session_scope
    from upm_control_plane.bootstrap import init_db
    from upm_dataplane import get_gateway, reset_gateway

    get_settings.cache_clear()
    reset_engine()
    reset_gateway()

    from upm_backend.seed import seed_demo
    from upm_ingestion.orchestrator import resolve_job_id, run_job_inline

    init_db()
    with session_scope() as session:
        info = seed_demo(session)
    gw = get_gateway()
    for name in info["jobs"]:
        run_job_inline(resolve_job_id(name), gateway=gw)
    reset_gateway()

    from upm_backend.main import create_app

    with TestClient(create_app()) as c:
        yield c

    reset_engine()
    reset_gateway()
    get_settings.cache_clear()


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_build_and_query(client):
    token = _login(client, "builder@upm.com", "builder12345")

    built = client.post("/api/graph/build", headers=_auth(token), json={})
    assert built.status_code == 200, built.text
    assert built.json()["nodes"] > 0

    stats = client.get("/api/graph/stats", headers=_auth(token)).json()
    assert stats["nodes"] == built.json()["nodes"]
    assert stats["edges"] >= 1

    sub = client.get("/api/graph/subgraph", headers=_auth(token)).json()
    assert len(sub["nodes"]) > 0
    # Pick a node that has an edge and expand it.
    node_id = sub["edges"][0]["src"]
    ego = client.get(f"/api/graph/node/{node_id}/ego", headers=_auth(token))
    assert ego.status_code == 200, ego.text
    assert any(n["id"] == node_id for n in ego.json()["nodes"])
    assert len(ego.json()["edges"]) >= 1


def test_search(client):
    token = _login(client, "viewer@upm.com", "viewer12345")
    client.post("/api/graph/build", headers=_auth(_login(client, "builder@upm.com", "builder12345")),
                json={})
    # Every demo cell node is labelled "Cell <id>"; search by the type word.
    r = client.get("/api/graph/search", headers=_auth(token), params={"q": "cell"})
    assert r.status_code == 200, r.text
    assert len(r.json()["results"]) > 0


def test_docs_ingestion_wikilinks(client, tmp_path):
    token = _login(client, "builder@upm.com", "builder12345")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# Alpha\nsee [[b]] for details.\n", encoding="utf-8")
    (vault / "b.md").write_text("# Beta\nstandalone note.\n", encoding="utf-8")

    built = client.post("/api/graph/build", headers=_auth(token),
                        json={"docs_dir": str(vault)}).json()
    assert built["docs"] == 2
    stats = client.get("/api/graph/stats", headers=_auth(token)).json()
    assert stats["by_type"].get("doc") == 2

    ego = client.get("/api/graph/node/doc:a/ego", headers=_auth(token)).json()
    assert any(e["rel"] == "links" and e["dst"] == "doc:b" for e in ego["edges"])


def test_docs_content_frontmatter_and_search(client, tmp_path):
    token = _login(client, "builder@upm.com", "builder12345")
    vault = tmp_path / "vault"
    (vault / "runbooks").mkdir(parents=True)
    (vault / "runbooks" / "escalation.md").write_text(
        "---\ntitle: Escalation Runbook\ntags:\n  - runbook\n  - process\naliases:\n  - Escalation\n---\n"
        "# Escalation Runbook\n\nPage on-call when the z-score exceeds five.\n",
        encoding="utf-8",
    )
    built = client.post("/api/graph/build", headers=_auth(token),
                        json={"docs_dir": str(vault)}).json()
    assert built["docs"] == 1

    # doc endpoint returns full content + parsed tags (frontmatter, not the H1).
    doc = client.get("/api/graph/doc/doc:runbooks/escalation", headers=_auth(token))
    assert doc.status_code == 200, doc.text
    body = doc.json()
    assert body["label"] == "Escalation Runbook"
    assert set(body["props"]["tags"]) == {"runbook", "process"}
    assert "Page on-call" in body["props"]["content"]

    # full-text-ish search over doc content, available to viewers.
    viewer = _login(client, "viewer@upm.com", "viewer12345")
    res = client.get("/api/graph/docsearch", headers=_auth(viewer), params={"q": "on-call"})
    assert res.status_code == 200, res.text
    hits = res.json()["results"]
    assert any(h["id"] == "doc:runbooks/escalation" for h in hits)
    assert "on-call" in hits[0]["snippet"].lower()


def test_build_requires_author(client):
    viewer = _login(client, "viewer@upm.com", "viewer12345")
    assert client.post("/api/graph/build", headers=_auth(viewer), json={}).status_code == 403
