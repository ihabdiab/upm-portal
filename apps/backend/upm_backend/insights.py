"""Proactive insights engine (§AI): robust anomaly detection + an operational briefing.

The assistant goes from reactive Q&A to *proactive* — it can compute real outliers (no
hallucination) and assemble a "what changed / what needs attention" briefing. Everything is
SELECT-only over the Gateway read path; statistics are computed in Python from aggregates.

Anomaly method: robust z-score using median + MAD (median absolute deviation), which is
resistant to the very outliers we're hunting. Falls back to mean/std when MAD is zero.
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta

from upm_control_plane.models import JobConfig, JobRun, TableRegistry
from upm_sql_tools.dialects import approx_distinct, try_cast_double
from upm_sql_tools.identifiers import quote_ident, validate_ident

from upm_backend.config import Settings
from upm_backend.freshness import is_stale, schedule_interval_seconds

_NUMERIC = (
    "INT", "DEC", "DOUBLE", "FLOAT", "REAL", "BIGINT", "HUGEINT", "NUMERIC",
    "TINYINT", "SMALLINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT",
)
# Columns we prefer as the "interesting metric" / "natural grouping", by name.
_METRIC_HINTS = ("TRAFFIC", "DROP", "CALL", "RATE", "UTIL", "FAIL", "SETUP", "ERAB", "THP", "PRB")
_DIM_HINTS = ("REGION", "GOVERNORATE", "TECHNOLOGY", "VENDOR", "AREA", "CLUSTER", "BAND")
_TIME_HINTS = ("TIMESTAMP", "DATETIME", "DATE_ID", "PERIOD", "TIME", "DATE", "TS")


def _is_numeric(duck_type: str) -> bool:
    return any(k in duck_type.upper() for k in _NUMERIC)


def _is_text(duck_type: str) -> bool:
    t = duck_type.upper()
    return "CHAR" in t or "STRING" in t or t == "TEXT"


def _robust_scores(values: list[float]) -> tuple[list[float], dict]:
    """Return (scores, stats). Score is a robust z (median+MAD), or mean/std fallback."""
    n = len(values)
    if n < 3:
        return [0.0] * n, {"n": n, "method": "insufficient"}
    median = statistics.median(values)
    mad = statistics.median([abs(v - median) for v in values])
    if mad > 0:
        scores = [0.6745 * (v - median) / mad for v in values]
        return scores, {"n": n, "method": "median_mad", "median": median, "mad": mad}
    mean = statistics.fmean(values)
    std = statistics.pstdev(values)
    if std > 0:
        return [(v - mean) / std for v in values], {"n": n, "method": "mean_std",
                                                    "mean": mean, "std": std}
    return [0.0] * n, {"n": n, "method": "degenerate"}


def detect_anomalies(
    gateway, table: str, metric: str, dimension: str,
    *, agg: str = "sum", k: float = 3.5, limit: int = 50,
) -> dict:
    """Cross-sectional outliers: aggregate `metric` by `dimension`, flag |robust z| >= k.

    Works on snapshot data (which cells/regions are outliers right now) and on any
    categorical breakdown. Returns the ranked anomalies plus the stats used.
    """
    validate_ident(table)
    validate_ident(metric)
    validate_ident(dimension)
    if agg not in ("sum", "avg", "max", "min", "count"):
        agg = "sum"
    qt, qm, qd = quote_ident(table), quote_ident(metric), quote_ident(dimension)
    dialect = getattr(gateway, "dialect", "duckdb")
    val_expr = "count(*)" if agg == "count" else f"{agg}({try_cast_double(qm, dialect)})"
    sql = (
        f"SELECT {qd} AS key, {val_expr} AS value "
        f"FROM {qt} WHERE {qd} IS NOT NULL GROUP BY 1 HAVING value IS NOT NULL"
    )
    _, rows = gateway.execute_read(sql, [])
    pairs = [(r["key"], float(r["value"])) for r in rows if r["value"] is not None]
    values = [v for _, v in pairs]
    scores, stats = _robust_scores(values)

    anomalies = []
    for (key, value), score in zip(pairs, scores, strict=False):
        if abs(score) >= k:
            anomalies.append({
                "key": key, "value": value, "score": round(score, 2),
                "direction": "high" if score > 0 else "low",
            })
    anomalies.sort(key=lambda a: abs(a["score"]), reverse=True)
    return {
        "table": table, "metric": metric, "dimension": dimension, "agg": agg,
        "k": k, "groups": len(pairs), "stats": stats,
        "anomalies": anomalies[:limit],
    }


def _columns(gateway, table: str) -> list[tuple[str, str]]:
    return [(c.name, c.type) for c in gateway.table_columns(table)]


def _pick_metric(cols: list[tuple[str, str]]) -> str | None:
    numeric = [n for n, t in cols if _is_numeric(t)]
    if not numeric:
        return None
    for hint in _METRIC_HINTS:
        for n in numeric:
            if hint in n.upper():
                return n
    return numeric[0]


def _pick_dimension(gateway, table: str, cols: list[tuple[str, str]]) -> str | None:
    """A low-cardinality text column makes a good grouping. Prefer known dimension names."""
    text = [n for n, t in cols if _is_text(t)]
    if not text:
        return None
    by_name = sorted(text, key=lambda n: next(
        (i for i, h in enumerate(_DIM_HINTS) if h in n.upper()), len(_DIM_HINTS)))
    qt = quote_ident(table)
    dialect = getattr(gateway, "dialect", "duckdb")
    for n in by_name:
        try:
            _, r = gateway.execute_read(
                f"SELECT {approx_distinct(quote_ident(n), dialect)} AS d FROM {qt}", [])
            d = int(r[0]["d"]) if r else 0
        except Exception:  # noqa: BLE001
            continue
        if 2 <= d <= 60:
            return n
    return None


def briefing(gateway, session, settings: Settings, *, max_tables: int = 6) -> dict:
    """Assemble an operational briefing: freshness, recent failures, and the single biggest
    cross-sectional anomaly per (auto-detected) table. Deterministic text + structured data."""
    regs = (
        session.query(TableRegistry)
        .filter(TableRegistry.is_visible.is_(True))
        .order_by(TableRegistry.row_count.desc())
        .all()
    )

    stale = []
    for r in regs:
        schedule = None
        if r.source_job_id is not None:
            job = session.get(JobConfig, r.source_job_id)
            schedule = job.schedule if job else None
        interval = schedule_interval_seconds(schedule)
        if is_stale(r.last_load_succeeded_at, interval, settings.stale_k):
            stale.append(r.table_name)

    since = datetime.now(UTC) - timedelta(hours=24)
    failures = (
        session.query(JobRun, JobConfig.name)
        .join(JobConfig, JobConfig.id == JobRun.job_config_id)
        .filter(JobRun.status == "failed", JobRun.started_at >= since)
        .order_by(JobRun.id.desc()).limit(10).all()
    )
    failed = [{"job": name, "run_id": run.id, "error": run.error} for run, name in failures]

    findings = []
    for r in regs[:max_tables]:
        cols = _columns(gateway, r.table_name)
        metric = _pick_metric(cols)
        dim = _pick_dimension(gateway, r.table_name, cols)
        if not metric or not dim:
            continue
        try:
            res = detect_anomalies(gateway, r.table_name, metric, dim, agg="sum")
        except Exception:  # noqa: BLE001
            continue
        if res["anomalies"]:
            top = res["anomalies"][0]
            findings.append({
                "table": r.table_name, "metric": metric, "dimension": dim,
                "top": top, "count": len(res["anomalies"]),
            })

    lines = []
    if stale:
        lines.append(f"⚠️ {len(stale)} table(s) past their freshness budget: {', '.join(stale[:5])}.")
    if failed:
        lines.append(f"❌ {len(failed)} job failure(s) in the last 24h: "
                     f"{', '.join(sorted({f['job'] for f in failed}))}.")
    for f in findings:
        t = f["top"]
        lines.append(
            f"📈 {f['table']}: {f['dimension']}={t['key']!r} is a {t['direction']} outlier on "
            f"{f['metric']} (value {t['value']:.0f}, z={t['score']}); {f['count']} anomalous group(s).")
    if not lines:
        lines.append("✅ All visible tables fresh, no recent job failures, no standout anomalies.")

    return {
        "generated_at": datetime.now(UTC),
        "tables_scanned": len(regs),
        "stale": stale,
        "failures": failed,
        "findings": findings,
        "headline": lines[0],
        "lines": lines,
    }
