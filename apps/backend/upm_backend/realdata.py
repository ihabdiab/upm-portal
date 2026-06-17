"""Real-data ingestion helpers (§2, §8): load the CS sample CSV through the same CSV
ingestion path the UI uses, then build a dashboard over the real KPIs.

This dogfoods Option B end-to-end and replaces the synthetic dummy data with the actual
circuit-switched cell dataset.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy.orm import Session
from upm_control_plane.models import Dashboard, JobConfig, TableRegistry, Upload
from upm_ingestion.inference import infer_csv
from upm_shared.enums import LoadMode, SourceKind
from upm_shared.jobs import JobDefinition, JobSource, Schedule

from upm_backend.jobmap import definition_to_kwargs


def create_csv_job(
    session: Session,
    *,
    path: str,
    table: str,
    job_name: str | None = None,
    columns: list[str] | None = None,
    load_mode: LoadMode = LoadMode.FULL,
    key_columns: list[str] | None = None,
    created_by: int | None = None,
) -> int:
    """Register an Upload (pointing at an existing file) + a CSV job. Returns job id."""
    abspath = str(Path(path).resolve())
    if not Path(abspath).exists():
        raise FileNotFoundError(abspath)

    inferred = infer_csv(abspath)
    upload_id = str(uuid.uuid4())
    session.add(
        Upload(
            id=upload_id,
            original_filename=Path(abspath).name,
            stored_path=abspath,
            kind="csv",
            delimiter=inferred.delimiter,
            has_header=bool(inferred.has_header) if inferred.has_header is not None else True,
            row_estimate=inferred.row_estimate,
            inferred_schema=inferred.model_dump(),
            suggested_table=table,
            created_by=created_by,
        )
    )
    session.flush()

    jd = JobDefinition(
        name=job_name or f"load_{table}",
        source=JobSource(kind=SourceKind.CSV, upload_id=upload_id, columns=columns or []),
        target_table=table,
        schedule=Schedule(every="1d"),
        load_mode=load_mode,
        key_columns=key_columns or [],
    )
    row = session.query(JobConfig).filter(JobConfig.name == jd.name).one_or_none()
    if row is None:
        row = JobConfig(**definition_to_kwargs(jd, created_by=created_by), created_by=created_by)
        session.add(row)
        session.flush()
    else:
        for k, v in definition_to_kwargs(jd, created_by=created_by).items():
            setattr(row, k, v)
    if session.get(TableRegistry, table) is None:
        session.add(TableRegistry(table_name=table, source_job_id=row.id, is_visible=False))
    return row.id


def _cs_dashboard_def(table: str) -> dict:
    """Aggregation-first dashboard for the real CS snapshot (single date/hour, many cells)."""
    src = {"table": table}
    return {
        "version": 1,
        "layout": {"cols": 12, "rowHeight": 40},
        "widgets": [
            {
                "id": "kpi_traffic_3g", "type": "kpi", "title": "Total CS traffic (3G)",
                "source": src,
                "query": {"table": table,
                          "aggregations": [{"fn": "sum", "col": "TRAFFIC_3G", "as": "value"}]},
                "viz": {"value": "value", "unit": "Erl", "precision": 0},
                "grid": {"x": 0, "y": 0, "w": 3, "h": 3},
            },
            {
                "id": "kpi_calls_3g", "type": "kpi", "title": "Total calls (3G)",
                "source": src,
                "query": {"table": table,
                          "aggregations": [{"fn": "sum", "col": "TOTAL_CALLS_3G", "as": "value"}]},
                "viz": {"value": "value", "precision": 0},
                "grid": {"x": 3, "y": 0, "w": 3, "h": 3},
            },
            {
                "id": "pie_tech", "type": "pie", "title": "Cells by technology",
                "source": src,
                "query": {"table": table, "aggregations": [{"fn": "count", "as": "value"}],
                          "groupBy": ["TECHNOLOGY"], "sort": [{"col": "TECHNOLOGY", "dir": "asc"}]},
                "viz": {"x": "TECHNOLOGY", "y": "value"},
                "grid": {"x": 6, "y": 0, "w": 6, "h": 6},
            },
            {
                "id": "bar_traffic_region", "type": "bar", "title": "CS traffic (3G) by region",
                "source": src,
                "query": {"table": table,
                          "aggregations": [{"fn": "sum", "col": "TRAFFIC_3G", "as": "traffic"}],
                          "groupBy": ["REGION"], "sort": [{"col": "REGION", "dir": "asc"}]},
                "viz": {"x": "REGION", "y": "traffic"},
                "grid": {"x": 0, "y": 3, "w": 6, "h": 6},
            },
            {
                "id": "bar_drops_region", "type": "bar", "title": "Call drops (3G) by region",
                "source": src,
                "query": {"table": table,
                          "aggregations": [{"fn": "sum", "col": "DROP_NUM_3G", "as": "drops"}],
                          "groupBy": ["REGION"], "sort": [{"col": "REGION", "dir": "asc"}]},
                "viz": {"x": "REGION", "y": "drops"},
                "grid": {"x": 6, "y": 6, "w": 6, "h": 6},
            },
            {
                "id": "tbl_governorate", "type": "table", "title": "Traffic & drops by governorate",
                "source": src,
                "query": {"table": table,
                          "aggregations": [
                              {"fn": "sum", "col": "TRAFFIC_3G", "as": "traffic"},
                              {"fn": "sum", "col": "DROP_NUM_3G", "as": "drops"},
                          ],
                          "groupBy": ["GOVERNORATE"],
                          "sort": [{"col": "traffic", "dir": "desc"}], "limit": 25},
                "viz": {},
                "grid": {"x": 0, "y": 9, "w": 12, "h": 7},
            },
        ],
    }


def build_cs_dashboard(session: Session, project_id: int, created_by: int, table: str) -> int:
    name = "CS Cell KPIs (real data)"
    dash = (
        session.query(Dashboard)
        .filter(Dashboard.project_id == project_id, Dashboard.name == name)
        .one_or_none()
    )
    definition = _cs_dashboard_def(table)
    if dash is None:
        dash = Dashboard(project_id=project_id, name=name, definition=definition,
                         version=1, created_by=created_by)
        session.add(dash)
        session.flush()
    else:
        dash.definition = definition
    return dash.id


# ---- Geospatial demo (Phase 3): KPIs x sites -> one mapped point per site ----

def geo_join_sql(kpi_table: str, geo_table: str) -> str:
    """One row per site: its coordinates (from the geo table) + summed CS KPIs.
    This is exactly what the Explore page emits for a join — a duckdb_query transform."""
    return (
        f'SELECT b."SITE" AS site, '
        f'any_value(g."LATITUDE") AS lat, any_value(g."LONGITUDE") AS lon, '
        f'any_value(g."GOVERNORATE") AS governorate, '
        f'sum(b."TRAFFIC_3G") AS traffic_3g, sum(b."DROP_NUM_3G") AS drops_3g '
        f'FROM "{kpi_table}" b JOIN "{geo_table}" g ON b."SITE" = g."SITE_ID" '
        f'GROUP BY b."SITE"'
    )


def create_duckdb_query_job(
    session: Session, *, name: str, sql: str, target_table: str, created_by: int | None = None
) -> int:
    """Register a DuckDB transform job (Gateway runs the SELECT and materializes a table)."""
    jd = JobDefinition(
        name=name,
        source=JobSource(kind=SourceKind.DUCKDB_QUERY, duckdb_sql=sql),
        target_table=target_table,
        schedule=Schedule(every="1d"),
        load_mode=LoadMode.FULL,
    )
    row = session.query(JobConfig).filter(JobConfig.name == name).one_or_none()
    if row is None:
        row = JobConfig(**definition_to_kwargs(jd, created_by=created_by), created_by=created_by)
        session.add(row)
        session.flush()
    else:
        for k, v in definition_to_kwargs(jd, created_by=created_by).items():
            setattr(row, k, v)
    if session.get(TableRegistry, target_table) is None:
        session.add(TableRegistry(table_name=target_table, source_job_id=row.id, is_visible=False))
    return row.id


def _geo_dashboard_def(table: str) -> dict:
    src = {"table": table}
    return {
        "version": 1,
        "layout": {"cols": 12, "rowHeight": 40},
        "widgets": [
            {
                "id": "map_sites", "type": "map", "title": "CS sites — CS traffic (3G)",
                "source": src,
                "query": {"table": table, "columns": [], "limit": 5000},
                "viz": {"lat": "lat", "lon": "lon",
                        "tooltip": ["site", "governorate", "traffic_3g", "drops_3g"],
                        "layers": [
                            {"layer": "hexbin", "colorBy": "traffic_3g", "radius": 25000,
                             "opacity": 0.85, "extruded": True, "elevationScale": 40, "visible": True},
                            {"layer": "points", "colorBy": "drops_3g", "sizeBy": "traffic_3g",
                             "opacity": 0.9, "visible": True},
                        ]},
                "grid": {"x": 0, "y": 0, "w": 12, "h": 15},
            },
            {
                "id": "bar_gov", "type": "bar", "title": "CS traffic (3G) by governorate",
                "source": src,
                "query": {"table": table,
                          "aggregations": [{"fn": "sum", "col": "traffic_3g", "as": "traffic"}],
                          "groupBy": ["governorate"], "sort": [{"col": "traffic", "dir": "desc"}],
                          "limit": 25},
                "viz": {"x": "governorate", "y": "traffic"},
                "grid": {"x": 0, "y": 15, "w": 6, "h": 8},
            },
            {
                "id": "tbl_sites", "type": "table", "title": "Per-site detail",
                "source": src,
                "query": {"table": table, "columns": [],
                          "sort": [{"col": "traffic_3g", "dir": "desc"}], "limit": 100},
                "viz": {},
                "grid": {"x": 6, "y": 15, "w": 6, "h": 8},
            },
        ],
    }


def build_geo_dashboard(session: Session, project_id: int, created_by: int, table: str) -> int:
    name = "CS Sites Map (geospatial)"
    dash = (
        session.query(Dashboard)
        .filter(Dashboard.project_id == project_id, Dashboard.name == name)
        .one_or_none()
    )
    definition = _geo_dashboard_def(table)
    if dash is None:
        dash = Dashboard(project_id=project_id, name=name, definition=definition,
                         version=1, created_by=created_by)
        session.add(dash)
        session.flush()
    else:
        dash.definition = definition
    return dash.id
