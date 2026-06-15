"""Data Wrangler backend (a Data-Wrangler-style profiler over DuckDB).

The frontend compiles an operation stack into a single read-only SELECT; these endpoints
profile that SELECT: per-column stats (type, missing, distinct, min/max/mean) in one wide
query, and an on-demand per-column distribution (numeric histogram or categorical top-k).
Everything is SELECT-only validated and runs through the Gateway's read path.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from upm_sql_tools.identifiers import IdentifierError, quote_ident
from upm_sql_tools.validate import SqlValidationError, assert_select_only

from upm_backend.deps import UserContext, get_services, require_cap

router = APIRouter(tags=["wrangle"], prefix="/wrangle")

_NUMERIC = (
    "INT", "DEC", "DOUBLE", "FLOAT", "REAL", "BIGINT", "HUGEINT", "NUMERIC",
    "TINYINT", "SMALLINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT",
)


def _is_numeric(duck_type: str) -> bool:
    return any(k in duck_type.upper() for k in _NUMERIC)


def _validate(sql: str) -> None:
    try:
        assert_select_only(sql, dialect="duckdb")
    except SqlValidationError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


class ProfileBody(BaseModel):
    sql: str = Field(min_length=1, max_length=200_000)


class ColumnBody(BaseModel):
    sql: str = Field(min_length=1, max_length=200_000)
    column: str
    numeric: bool = False
    bins: int = Field(default=20, ge=2, le=60)


@router.post("/profile")
def profile(
    body: ProfileBody,
    _: UserContext = Depends(require_cap("job:author")),
    services=Depends(get_services),
) -> dict:
    _validate(body.sql)
    gw = services.gateway
    try:
        _, desc = gw.execute_read(f"DESCRIBE ({body.sql})", [])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"query error: {e}")

    cols = [(d["column_name"], str(d["column_type"])) for d in desc]
    try:
        parts = ['count(*) AS "__n"']
        for name, t in cols:
            q = quote_ident(name)
            parts.append(f'count({q}) AS "nn::{name}"')
            parts.append(f'approx_count_distinct({q}) AS "dc::{name}"')
            if _is_numeric(t):
                parts.append(f'min({q}) AS "mn::{name}"')
                parts.append(f'max({q}) AS "mx::{name}"')
                parts.append(f'avg(TRY_CAST({q} AS DOUBLE)) AS "av::{name}"')
    except IdentifierError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"invalid column: {e}")

    try:
        _, rows = gw.execute_read(f"SELECT {', '.join(parts)} FROM ({body.sql})", [])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"profile failed: {e}")

    row = rows[0] if rows else {}
    n = int(row.get("__n") or 0)
    out = []
    for name, t in cols:
        nn = int(row.get(f"nn::{name}") or 0)
        out.append({
            "name": name, "type": t, "numeric": _is_numeric(t),
            "count": n, "non_null": nn, "nulls": n - nn,
            "distinct": int(row.get(f"dc::{name}") or 0),
            "min": row.get(f"mn::{name}"), "max": row.get(f"mx::{name}"),
            "mean": row.get(f"av::{name}"),
        })
    return {"row_count": n, "columns": jsonable_encoder(out)}


@router.post("/column")
def column(
    body: ColumnBody,
    _: UserContext = Depends(require_cap("job:author")),
    services=Depends(get_services),
) -> dict:
    _validate(body.sql)
    gw = services.gateway
    try:
        q = quote_ident(body.column)
    except IdentifierError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"invalid column: {e}")

    try:
        if body.numeric:
            _, mm = gw.execute_read(
                f"SELECT min(TRY_CAST({q} AS DOUBLE)) lo, max(TRY_CAST({q} AS DOUBLE)) hi "
                f"FROM ({body.sql})", []
            )
            lo, hi = (mm[0]["lo"], mm[0]["hi"]) if mm else (None, None)
            if lo is None or hi is None or hi == lo:
                return {"kind": "numeric", "bins": [], "lo": lo, "hi": hi}
            bins = body.bins
            width = (hi - lo) / bins
            _, rows = gw.execute_read(
                f"SELECT least(floor((TRY_CAST({q} AS DOUBLE) - {lo}) / {width}), {bins - 1}) AS b, "
                f"count(*) AS c FROM ({body.sql}) WHERE {q} IS NOT NULL GROUP BY b ORDER BY b", []
            )
            out = [{"x": round(lo + int(r["b"]) * width, 4), "count": int(r["c"])} for r in rows]
            return {"kind": "numeric", "bins": out, "lo": lo, "hi": hi, "width": width}
        # categorical top-k
        _, rows = gw.execute_read(
            f"SELECT {q} AS v, count(*) AS c FROM ({body.sql}) GROUP BY 1 ORDER BY c DESC LIMIT 12", []
        )
        return {"kind": "categorical", "values": jsonable_encoder(
            [{"value": r["v"], "count": int(r["c"])} for r in rows]
        )}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"distribution failed: {e}")
