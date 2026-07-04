"""Small dialect shims for the two analytics engines (duckdb | clickhouse).

Only the expressions that actually differ live here; everything else the platform emits
is common SQL. `any_value` is deliberately absent — ClickHouse >= 23.4 accepts it as an
alias of `any`, so both engines take it as-is.
"""

from __future__ import annotations


def placeholder(dialect: str = "duckdb") -> str:
    """Positional bind marker: DuckDB '?', clickhouse-connect '%s' (client-side binding)."""
    return "?" if dialect == "duckdb" else "%s"


def approx_distinct(expr: str, dialect: str = "duckdb") -> str:
    """Approximate distinct count of a pre-quoted expression."""
    if dialect == "clickhouse":
        return f"uniq({expr})"
    return f"approx_count_distinct({expr})"


def try_cast_double(expr: str, dialect: str = "duckdb") -> str:
    """Cast to double, NULL on failure, for a pre-quoted expression."""
    if dialect == "clickhouse":
        return f"accurateCastOrNull({expr}, 'Float64')"
    return f"TRY_CAST({expr} AS DOUBLE)"


def describe_query(sql: str, dialect: str = "duckdb") -> str:
    """Column names/types of a validated SELECT without running it."""
    if dialect == "clickhouse":
        return f"DESCRIBE TABLE ({sql})"
    return f"DESCRIBE ({sql})"


def stddev_fn(expr: str, dialect: str = "duckdb") -> str:
    """Sample standard deviation (ClickHouse has no bare `stddev`)."""
    if dialect == "clickhouse":
        return f"stddevSamp({expr})"
    return f"stddev({expr})"
