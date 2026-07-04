"""Dialect shims + dialect-aware builder rendering + clickhouse validation."""

from __future__ import annotations

import pytest
from upm_shared.query import QueryRequest
from upm_sql_tools.dialects import (
    approx_distinct,
    describe_query,
    placeholder,
    stddev_fn,
    try_cast_double,
)
from upm_sql_tools.duckdb_builder import build_count_select, build_read_select
from upm_sql_tools.validate import SqlValidationError, assert_select_only


def test_expression_helpers():
    assert placeholder("duckdb") == "?" and placeholder("clickhouse") == "%s"
    assert approx_distinct('"c"', "duckdb") == 'approx_count_distinct("c")'
    assert approx_distinct('"c"', "clickhouse") == 'uniq("c")'
    assert try_cast_double('"c"', "duckdb") == 'TRY_CAST("c" AS DOUBLE)'
    assert try_cast_double('"c"', "clickhouse") == "accurateCastOrNull(\"c\", 'Float64')"
    assert describe_query("SELECT 1", "duckdb") == "DESCRIBE (SELECT 1)"
    assert describe_query("SELECT 1", "clickhouse") == "DESCRIBE TABLE (SELECT 1)"
    assert stddev_fn('"c"', "duckdb") == 'stddev("c")'
    assert stddev_fn('"c"', "clickhouse") == 'stddevSamp("c")'


def test_builder_renders_dialect_placeholders():
    q = QueryRequest(table="t", filters=[{"col": "region", "op": "=", "value": "North"}],
                     page=1, limit=10)
    sql_d, params_d = build_read_select(q)
    assert "?" in sql_d and "%s" not in sql_d
    sql_c, params_c = build_read_select(q, dialect="clickhouse")
    assert "%s" in sql_c and "?" not in sql_c
    assert params_d == params_c == ["North", 10, 0]

    count_c, cp = build_count_select(q, dialect="clickhouse")
    assert "%s" in count_c and cp == ["North"]


def test_builder_stddev_is_dialect_aware():
    q = QueryRequest(table="t", group_by=["region"],
                     aggregations=[{"fn": "stddev", "col": "traffic", "as": "s"}])
    sql_d, _ = build_read_select(q)
    assert 'stddev("traffic")' in sql_d
    sql_c, _ = build_read_select(q, dialect="clickhouse")
    assert 'stddevSamp("traffic")' in sql_c


def test_clickhouse_validation_accepts_selects_and_rejects_writes():
    assert_select_only("SELECT uniq(x) FROM t", dialect="clickhouse")
    assert_select_only("SELECT accurateCastOrNull(x, 'Float64') FROM t",
                       dialect="clickhouse")
    with pytest.raises(SqlValidationError):
        assert_select_only("DROP TABLE t", dialect="clickhouse")
    with pytest.raises(SqlValidationError):
        assert_select_only("INSERT INTO t VALUES (1)", dialect="clickhouse")
