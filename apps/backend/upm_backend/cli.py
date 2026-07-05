"""`upm` CLI — init DB, seed the demo, run a job inline, or run the whole demo pipeline.

In dev these all run in one process that owns DuckDB, so they are safe to use while the
API server is stopped. Start the API afterwards to read the loaded data.
"""

from __future__ import annotations

import argparse
import json

from upm_backend.config import get_settings
from upm_backend.runtime import apply_runtime_env


def _init_schema() -> None:
    from upm_control_plane import session_scope
    from upm_control_plane.bootstrap import init_db, seed_rbac

    init_db()
    with session_scope() as session:
        seed_rbac(session)


def cmd_init_db(_args: argparse.Namespace) -> None:
    apply_runtime_env(get_settings())
    _init_schema()
    print("control plane initialized + RBAC seeded")


def cmd_seed(_args: argparse.Namespace) -> None:
    apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope

    from upm_backend.seed import seed_demo

    with session_scope() as session:
        info = seed_demo(session)
    print(json.dumps(info, indent=2))


def cmd_run_job(args: argparse.Namespace) -> None:
    apply_runtime_env(get_settings())
    from upm_dataplane import get_gateway
    from upm_ingestion.orchestrator import resolve_job_id, run_job_inline

    gw = get_gateway()
    try:
        result = run_job_inline(resolve_job_id(args.job), gateway=gw)
    finally:
        gw.close()
    print(json.dumps(result, indent=2, default=str))


def cmd_demo(_args: argparse.Namespace) -> None:
    apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway
    from upm_ingestion.orchestrator import resolve_job_id, run_job_inline

    from upm_backend.seed import seed_demo

    with session_scope() as session:
        info = seed_demo(session)

    gw = get_gateway()
    try:
        for name in info["jobs"]:
            result = run_job_inline(resolve_job_id(name), gateway=gw)
            print(f"  loaded {name}: {result['rows_written']} rows -> {result['table']}")
    finally:
        gw.close()

    print("\nDemo ready. Start the API and log in:")
    for u in info["users"]:
        print(f"  {u['role']:8} {u['email']} / {u['password']}")
    print("\nBuild the knowledge graph (+ the sample Obsidian vault):")
    print("  uv run upm kg-build --docs docs/vault-sample")


def cmd_load_csv(args: argparse.Namespace) -> None:
    """Ingest a CSV file end-to-end via the CSV source (upload record + job + inline run)."""
    apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway
    from upm_ingestion.orchestrator import run_job_inline

    from upm_backend.realdata import create_csv_job

    with session_scope() as session:
        job_id = create_csv_job(
            session, path=args.path, table=args.table, job_name=args.name
        )
    gw = get_gateway()
    try:
        result = run_job_inline(job_id, gateway=gw)
    finally:
        gw.close()
    print(json.dumps(result, indent=2, default=str))


def cmd_cs_demo(args: argparse.Namespace) -> None:
    """Real-data demo: users/project + ingest the CS sample CSV + build a CS dashboard."""
    apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway
    from upm_ingestion.orchestrator import run_job_inline

    from upm_backend.realdata import build_cs_dashboard, create_csv_job
    from upm_backend.seed import seed_users_and_project

    with session_scope() as session:
        users, project = seed_users_and_project(session)
        admin_id = users["admin@upm.com"].id
        job_id = create_csv_job(
            session, path=args.path, table=args.table, job_name="load_cs_cell",
            created_by=admin_id,
        )
        build_cs_dashboard(session, project.id, admin_id, args.table)

    gw = get_gateway()
    try:
        result = run_job_inline(job_id, gateway=gw)
    finally:
        gw.close()
    print(f"loaded {result['rows_written']} rows -> {result['table']} (v{result['table_version']})")
    print("Real-CS dashboard built. Start the API and log in as admin@upm.com / admin12345")


def cmd_geo_demo(args: argparse.Namespace) -> None:
    """Geospatial demo: ingest CS + sites (latin-1), join to a geo table, build a map dashboard."""
    apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway
    from upm_ingestion.orchestrator import run_job_inline

    from upm_backend.realdata import (
        build_geo_dashboard,
        create_csv_job,
        create_duckdb_query_job,
        geo_join_sql,
    )
    from upm_backend.seed import seed_users_and_project

    with session_scope() as session:
        users, project = seed_users_and_project(session)
        admin_id = users["admin@upm.com"].id
        cs_job = create_csv_job(session, path=args.cs, table="cs_cell", job_name="load_cs_cell",
                                created_by=admin_id)
        sites_job = create_csv_job(session, path=args.sites, table="sites", job_name="load_sites",
                                   created_by=admin_id)
        geo_job = create_duckdb_query_job(
            session, name="derive_cs_cell_geo",
            sql=geo_join_sql("cs_cell", "sites"), target_table="cs_cell_geo", created_by=admin_id,
        )
        build_geo_dashboard(session, project.id, admin_id, "cs_cell_geo")

    gw = get_gateway()
    try:
        # Order matters: materialize the base tables before the join transform runs.
        cs = run_job_inline(cs_job, gateway=gw)
        sites = run_job_inline(sites_job, gateway=gw)
        geo = run_job_inline(geo_job, gateway=gw)
    finally:
        gw.close()
    print(f"cs_cell: {cs['rows_written']} rows · sites: {sites['rows_written']} rows "
          f"(latin-1) · cs_cell_geo: {geo['row_count']} mapped sites")
    print("Start the API + frontend, then open the 'CS Sites Map (geospatial)' dashboard,")
    print("or go to Explore to build your own. Login: admin@upm.com / admin12345")


def cmd_backup(args: argparse.Namespace) -> None:
    """Snapshot the analytics DB (EXPORT DATABASE) to a timestamped backup directory."""
    settings = apply_runtime_env(get_settings())
    from upm_dataplane import get_gateway

    from upm_backend.maintenance import backup_database, prune_backups

    gw = get_gateway()
    try:
        manifest = backup_database(gw, settings, dest=args.dest)
    finally:
        gw.close()
    print(json.dumps(manifest, indent=2, default=str))
    if args.keep:
        print(json.dumps(prune_backups(settings, args.keep), indent=2))


def cmd_restore(args: argparse.Namespace) -> None:
    """Recover the analytics DB from a backup directory (IMPORT DATABASE)."""
    apply_runtime_env(get_settings())
    from upm_dataplane import get_gateway

    from upm_backend.maintenance import restore_database

    gw = get_gateway()
    try:
        result = restore_database(gw, args.src)
    finally:
        gw.close()
    print(json.dumps(result, indent=2, default=str))


def cmd_kg_build(args: argparse.Namespace) -> None:
    """Build the GraphRAG knowledge graph from DuckDB tables + anomalies (+ optional docs/vault)."""
    settings = apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway

    from upm_backend.kg import build_graph

    gw = get_gateway()
    try:
        with session_scope() as session:
            result = build_graph(
                gw, session, settings, docs_dir=args.docs or settings.docs_dir
            )
    finally:
        gw.close()
    print(json.dumps(result, indent=2, default=str))


def cmd_journal(_args: argparse.Namespace) -> None:
    """Write today's briefing + incident notes into the Obsidian vault (UPM_DOCS_DIR)."""
    settings = apply_runtime_env(get_settings())
    _init_schema()
    from upm_control_plane import session_scope
    from upm_dataplane import get_gateway

    from upm_backend.vault_writer import VaultNotConfigured, write_journal

    gw = get_gateway()
    try:
        with session_scope() as session:
            result = write_journal(gw, session, settings)
    except VaultNotConfigured as e:
        raise SystemExit(str(e))
    finally:
        gw.close()
    print(json.dumps(result, indent=2, default=str))


def cmd_maintain(args: argparse.Namespace) -> None:
    """Retention + compaction: prune old landing files and CHECKPOINT the DB."""
    settings = apply_runtime_env(get_settings())
    from upm_dataplane import get_gateway

    from upm_backend.maintenance import compact, prune_landing

    pruned = prune_landing(settings, keep_days=args.keep_days)
    gw = get_gateway()
    try:
        compact(gw)
    finally:
        gw.close()
    print(json.dumps({"landing": pruned, "compacted": True}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="upm", description="UPM platform CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="create tables + seed RBAC").set_defaults(func=cmd_init_db)
    sub.add_parser("seed", help="seed demo users/project/jobs/dashboard").set_defaults(func=cmd_seed)

    run = sub.add_parser("run-job", help="extract+load a job inline (dev)")
    run.add_argument("job", help="job name or id")
    run.set_defaults(func=cmd_run_job)

    sub.add_parser("demo", help="init + seed + load both synthetic demo jobs").set_defaults(
        func=cmd_demo
    )

    lc = sub.add_parser("load-csv", help="ingest a CSV file (upload + job + run) inline")
    lc.add_argument("path", help="path to the CSV file")
    lc.add_argument("table", help="target DuckDB table name")
    lc.add_argument("--name", default=None, help="job name (default load_<table>)")
    lc.set_defaults(func=cmd_load_csv)

    cs = sub.add_parser("cs-demo", help="real-data demo: ingest the CS sample CSV + dashboard")
    cs.add_argument(
        "--path",
        default="oracle-sample-data/CS+and+PS+cell+samples/CS_CELL_SAMPLE.csv",
        help="path to CS_CELL_SAMPLE.csv",
    )
    cs.add_argument("--table", default="cs_cell")
    cs.set_defaults(func=cmd_cs_demo)

    geo = sub.add_parser("geo-demo", help="ingest CS + sites + join -> map dashboard (geospatial)")
    geo.add_argument(
        "--cs", default="oracle-sample-data/CS+and+PS+cell+samples/CS_CELL_SAMPLE.csv",
        help="path to CS_CELL_SAMPLE.csv",
    )
    geo.add_argument("--sites", default="oracle-sample-data/sites.csv", help="path to sites.csv")
    geo.set_defaults(func=cmd_geo_demo)

    bk = sub.add_parser("backup", help="snapshot the analytics DB (EXPORT DATABASE)")
    bk.add_argument("--dest", default=None, help="output dir (default data/backups/backup-<ts>)")
    bk.add_argument("--keep", type=int, default=0, help="keep only N most recent auto backups")
    bk.set_defaults(func=cmd_backup)

    rs = sub.add_parser("restore", help="recover the analytics DB from a backup dir (IMPORT DATABASE)")
    rs.add_argument("src", help="path to a backup directory")
    rs.set_defaults(func=cmd_restore)

    mt = sub.add_parser("maintain", help="prune old landing files + CHECKPOINT (compaction)")
    mt.add_argument("--keep-days", type=int, default=None, help="landing retention window (days)")
    mt.set_defaults(func=cmd_maintain)

    kg = sub.add_parser("kg-build", help="build the GraphRAG knowledge graph (+ optional docs vault)")
    kg.add_argument("--docs", default=None, help="path to a Markdown/Obsidian vault to ingest")
    kg.set_defaults(func=cmd_kg_build)

    sub.add_parser(
        "journal", help="write today's briefing + incident notes into the Obsidian vault"
    ).set_defaults(func=cmd_journal)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
