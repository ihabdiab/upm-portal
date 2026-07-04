"""ClickHouseGateway — the production analytics engine behind the AnalyticsGateway surface.

Unlike DuckDB, ClickHouse accepts concurrent writers, so the backend can run multiple
replicas; the per-process lock below only serializes the (non-thread-safe)
clickhouse-connect client. Loads mirror the DuckDB flow — Parquet/SELECT -> staging ->
swap/insert — and bump table_registry identically via RegistryMixin:

  * FULL:   fill staging, then EXCHANGE TABLES (atomic; RENAME when the target is new).
  * APPEND: insert straight from staging into the target.
  * UPSERT: target is ReplacingMergeTree(_upm_loaded_at) ORDER BY key columns; insert the
            batch, then OPTIMIZE ... FINAL so a replay is idempotent and counts are
            deduplicated. OPTIMIZE FINAL rewrites parts — fine at this platform's table
            sizes; query-time FINAL is the escape hatch for very large tables.

Backups are portable Parquet-per-table + schema.sql (same shape the CLI restores), keeping
`upm backup/restore` engine-agnostic. ClickHouse-native BACKUP is an ops-level alternative.
"""

from __future__ import annotations

import threading
from pathlib import Path

from upm_shared.catalog import ColumnInfo
from upm_shared.enums import LoadMode
from upm_shared.loadcmd import LoadCommand, LoadResult
from upm_sql_tools.identifiers import quote_ident, validate_ident

from upm_dataplane.base import RegistryMixin

_NUMERIC_CH = ("Int", "UInt", "Float", "Decimal")


def _arrow_to_ch(dtype) -> str:
    """Map an Arrow type to a ClickHouse column type (parquet columns are nullable)."""
    import pyarrow as pa

    t = None
    if pa.types.is_boolean(dtype):
        t = "Bool"
    elif pa.types.is_integer(dtype):
        bits = dtype.bit_width
        t = f"{'UInt' if pa.types.is_unsigned_integer(dtype) else 'Int'}{bits}"
    elif pa.types.is_float32(dtype):
        t = "Float32"
    elif pa.types.is_floating(dtype):
        t = "Float64"
    elif pa.types.is_decimal(dtype):
        t = f"Decimal({dtype.precision}, {dtype.scale})"
    elif pa.types.is_date(dtype):
        t = "Date32"
    elif pa.types.is_timestamp(dtype):
        unit = {"s": 0, "ms": 3, "us": 6, "ns": 9}.get(dtype.unit, 3)
        t = f"DateTime64({unit})"
    if t is None:
        t = "String"
    return f"Nullable({t})"


class ClickHouseGateway(RegistryMixin):
    dialect = "clickhouse"

    def __init__(self, *, host: str, port: int, username: str, password: str,
                 database: str, secure: bool = False, client=None) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.database = database
        self.secure = secure
        self._lock = threading.RLock()
        self._client = client  # injectable for tests

    # ----- connection -----------------------------------------------------
    def _connection(self):
        if self._client is None:
            import clickhouse_connect

            self._client = clickhouse_connect.get_client(
                host=self.host, port=self.port, username=self.username,
                password=self.password, database=self.database, secure=self.secure,
            )
        return self._client

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:  # noqa: BLE001 - closing a dead client is fine
                    pass
                self._client = None

    def _command(self, sql: str) -> None:
        self._connection().command(sql)

    # ----- reads (server-side readonly under the sqlglot validation) -------
    def execute_read(self, sql: str, params: list | None = None) -> tuple[list[str], list[dict]]:
        with self._lock:
            res = self._connection().query(sql, parameters=params or None,
                                           settings={"readonly": 1})
            columns = list(res.column_names)
            rows = [dict(zip(columns, row, strict=False)) for row in res.result_rows]
            return columns, rows

    def table_exists(self, table: str) -> bool:
        validate_ident(table)
        with self._lock:
            res = self._connection().query(
                "SELECT 1 FROM system.tables WHERE database = currentDatabase() AND name = %s",
                parameters=[table],
            )
            return bool(res.result_rows)

    def table_columns(self, table: str) -> list[ColumnInfo]:
        if not self.table_exists(table):
            return []
        with self._lock:
            res = self._connection().query(
                "SELECT name, type FROM system.columns "
                "WHERE database = currentDatabase() AND table = %s ORDER BY position",
                parameters=[table],
            )
            return [ColumnInfo(name=r[0], type=str(r[1])) for r in res.result_rows]

    def sample_rows(self, table: str, n: int = 20) -> list[dict]:
        if not self.table_exists(table):
            return []
        _, rows = self.execute_read(f"SELECT * FROM {quote_ident(table)} LIMIT %s", [n])
        return rows

    def row_count(self, table: str) -> int:
        if not self.table_exists(table):
            return 0
        _, rows = self.execute_read(f"SELECT count(*) AS n FROM {quote_ident(table)}")
        return int(rows[0]["n"]) if rows else 0

    def profile_table(self, table: str, *, sample: int = 5) -> dict:
        """Per-column stats shaped exactly like DuckDB's SUMMARIZE keys (column_name,
        column_type, approx_unique, null_percentage, min, max, avg) + sample rows."""
        validate_ident(table)
        cols = self.table_columns(table)
        if not cols:
            return {"columns": [], "sample_rows": []}
        qt = quote_ident(table)
        parts = ["count(*) AS __n"]
        for i, c in enumerate(cols):
            q = quote_ident(c.name)
            parts.append(f"uniq({q}) AS u{i}")
            parts.append(f"round(100.0 * countIf({q} IS NULL) / greatest(count(*), 1), 2) AS np{i}")
            if any(k in c.type for k in _NUMERIC_CH):
                cast = f"accurateCastOrNull({q}, 'Float64')"
                parts.append(f"min({cast}) AS mn{i}")
                parts.append(f"max({cast}) AS mx{i}")
                parts.append(f"avg({cast}) AS av{i}")
        _, rows = self.execute_read(f"SELECT {', '.join(parts)} FROM {qt}")
        row = rows[0] if rows else {}
        stats = []
        for i, c in enumerate(cols):
            stats.append({
                "column_name": c.name, "column_type": c.type,
                "approx_unique": row.get(f"u{i}"), "null_percentage": row.get(f"np{i}"),
                "min": row.get(f"mn{i}"), "max": row.get(f"mx{i}"), "avg": row.get(f"av{i}"),
            })
        return {"columns": stats, "sample_rows": self.sample_rows(table, sample)}

    # ----- writes ----------------------------------------------------------
    def _fill_staging(self, staging_name: str, cmd: LoadCommand) -> int:
        """Create + fill the staging table from the load source; return its row count."""
        staging = quote_ident(staging_name)
        self._command(f"DROP TABLE IF EXISTS {staging}")
        if cmd.duckdb_sql:
            from upm_sql_tools.validate import assert_select_only

            assert_select_only(cmd.duckdb_sql, dialect="clickhouse")
            self._command(
                f"CREATE TABLE {staging} ENGINE = MergeTree ORDER BY tuple() AS {cmd.duckdb_sql}"
            )
        else:
            if not cmd.landing_path:
                raise ValueError("load command needs landing_path or duckdb_sql")
            import pyarrow.parquet as pq

            arrow = pq.read_table(cmd.landing_path)
            col_defs = ", ".join(
                f"{quote_ident(f.name)} {_arrow_to_ch(f.type)}" for f in arrow.schema
            )
            self._command(
                f"CREATE TABLE {staging} ({col_defs}) ENGINE = MergeTree ORDER BY tuple()"
            )
            self._connection().insert_arrow(staging_name, arrow)
        _, rows = self.execute_read(f"SELECT count(*) AS n FROM {staging}")
        return int(rows[0]["n"]) if rows else 0

    def load(self, cmd: LoadCommand) -> LoadResult:
        with self._lock:
            target = quote_ident(cmd.table)
            staging_name = f"{cmd.table}__staging"
            staging = quote_ident(staging_name)
            self._mark_load_started(cmd.table)
            try:
                rows_written = self._fill_staging(staging_name, cmd)

                if cmd.load_mode is LoadMode.FULL:
                    if self.table_exists(cmd.table):
                        self._command(f"EXCHANGE TABLES {staging} AND {target}")
                        self._command(f"DROP TABLE IF EXISTS {staging}")
                    else:
                        self._command(f"RENAME TABLE {staging} TO {target}")

                elif cmd.load_mode is LoadMode.APPEND:
                    if not self.table_exists(cmd.table):
                        self._command(f"RENAME TABLE {staging} TO {target}")
                    else:
                        self._command(f"INSERT INTO {target} SELECT * FROM {staging}")
                        self._command(f"DROP TABLE IF EXISTS {staging}")

                elif cmd.load_mode is LoadMode.UPSERT:
                    if not cmd.key_columns:
                        raise ValueError("upsert requires key_columns")
                    if not self.table_exists(cmd.table):
                        keys = ", ".join(quote_ident(k) for k in cmd.key_columns)
                        self._command(
                            f"CREATE TABLE {target} ENGINE = "
                            f"ReplacingMergeTree(_upm_loaded_at) ORDER BY ({keys}) "
                            f"SETTINGS allow_nullable_key = 1 AS "
                            f"SELECT *, now64(3) AS _upm_loaded_at FROM {staging} WHERE 1 = 0"
                        )
                    cols = ", ".join(
                        quote_ident(c.name) for c in self.table_columns(cmd.table)
                        if c.name != "_upm_loaded_at"
                    )
                    self._command(
                        f"INSERT INTO {target} ({cols}, \"_upm_loaded_at\") "
                        f"SELECT *, now64(3) FROM {staging}"
                    )
                    self._command(f"OPTIMIZE TABLE {target} FINAL")
                    self._command(f"DROP TABLE IF EXISTS {staging}")
                else:  # pragma: no cover - exhaustive
                    raise ValueError(f"unknown load mode {cmd.load_mode}")
            except Exception:
                self._mark_load_failed(cmd.table)
                raise

            _, cnt = self.execute_read(f"SELECT count(*) AS n FROM {target}")
            new_count = int(cnt[0]["n"]) if cnt else 0
            version = self._mark_load_succeeded(cmd, new_count)
            return LoadResult(table=cmd.table, rows_written=rows_written,
                              row_count=new_count, table_version=version)

    # ----- maintenance / backup --------------------------------------------
    def checkpoint(self) -> None:
        """No-op: ClickHouse merges parts in the background; `upm maintain` stays valid."""

    def _user_tables(self) -> list[str]:
        _, rows = self.execute_read(
            "SELECT name FROM system.tables "
            "WHERE database = currentDatabase() AND NOT is_temporary ORDER BY name"
        )
        return [r["name"] for r in rows if not r["name"].endswith("__staging")]

    def export_database(self, dest_dir: str) -> dict:
        """Portable backup: one Parquet per table + schema.sql (SHOW CREATE TABLE per table)."""
        import pyarrow.parquet as pq

        with self._lock:
            dest = Path(dest_dir)
            dest.mkdir(parents=True, exist_ok=True)
            tables = self._user_tables()
            ddl: list[str] = []
            for t in tables:
                create = self._connection().command(f"SHOW CREATE TABLE {quote_ident(t)}")
                ddl.append(str(create).replace("\\n", "\n") + ";")
                arrow = self._connection().query_arrow(f"SELECT * FROM {quote_ident(t)}")
                pq.write_table(arrow, dest / f"{t}.parquet")
            (dest / "schema.sql").write_text("\n\n".join(ddl), encoding="utf-8")
        return {"dest": str(dest_dir), "tables": tables, "table_count": len(tables)}

    def import_database(self, src_dir: str) -> dict:
        """Restore a portable backup: replay schema.sql, then insert each Parquet."""
        import pyarrow.parquet as pq

        with self._lock:
            src = Path(src_dir)
            schema = (src / "schema.sql").read_text(encoding="utf-8")
            for stmt in schema.split(";"):
                if stmt.strip():
                    self._command(stmt.strip())
            tables = []
            for f in sorted(src.glob("*.parquet")):
                table = f.stem
                self._connection().insert_arrow(table, pq.read_table(f))
                tables.append(table)
        return {"src": str(src_dir), "tables": tables, "table_count": len(tables)}
