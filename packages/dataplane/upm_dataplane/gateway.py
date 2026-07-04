"""DuckDBGateway — single-writer owner of the analytics file.

Design (ADR-002, §9):
  * Exactly one DuckDB connection per process, guarded by a re-entrant lock. Every read
    and write goes through it, so a separate worker can never open the file concurrently.
  * Writes follow extract->Parquet->staging->atomic-swap. The Parquet file is the load
    input *and* the replay log (ADR-006); re-running a command is idempotent.
  * On every successful load the Gateway updates `table_registry` (row_count,
    table_version++, freshness timestamps) — freshness and cache invalidation share the
    `table_version` lever (§10).
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import duckdb
from upm_shared.catalog import ColumnInfo
from upm_shared.enums import LoadMode
from upm_shared.loadcmd import LoadCommand, LoadResult
from upm_sql_tools.identifiers import quote_ident, validate_ident

from upm_dataplane.base import RegistryMixin


def _pq(path: str) -> str:
    """A safe single-quoted parquet path literal (forward slashes for Windows)."""
    norm = str(path).replace("\\", "/").replace("'", "''")
    return f"read_parquet('{norm}')"


class DuckDBGateway(RegistryMixin):
    dialect = "duckdb"

    def __init__(self, db_path: str, *, load_spatial: bool = False) -> None:
        self.db_path = db_path
        self._load_spatial = load_spatial
        self._lock = threading.RLock()
        self._conn: duckdb.DuckDBPyConnection | None = None

    # ----- connection -----------------------------------------------------
    def _connection(self) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = duckdb.connect(self.db_path)
            if self._load_spatial:
                try:
                    self._conn.execute("INSTALL spatial; LOAD spatial;")
                except Exception:  # noqa: BLE001 - offline / no extension is non-fatal
                    pass
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ----- reads (fanned out, read-only) ----------------------------------
    def execute_read(self, sql: str, params: list | None = None) -> tuple[list[str], list[dict]]:
        with self._lock:
            cur = self._connection().cursor()
            cur.execute(sql, params or [])
            columns = [d[0] for d in cur.description] if cur.description else []
            rows = [dict(zip(columns, row, strict=False)) for row in cur.fetchall()]
            return columns, rows

    def table_exists(self, table: str) -> bool:
        validate_ident(table)
        with self._lock:
            row = self._connection().execute(
                "SELECT 1 FROM information_schema.tables WHERE table_name = ?", [table]
            ).fetchone()
            return row is not None

    def table_columns(self, table: str) -> list[ColumnInfo]:
        if not self.table_exists(table):
            return []
        with self._lock:
            rows = self._connection().execute(f"DESCRIBE {quote_ident(table)}").fetchall()
        # DESCRIBE => (column_name, column_type, null, key, default, extra)
        return [ColumnInfo(name=r[0], type=str(r[1])) for r in rows]

    def sample_rows(self, table: str, n: int = 20) -> list[dict]:
        if not self.table_exists(table):
            return []
        cols, rows = self.execute_read(f"SELECT * FROM {quote_ident(table)} LIMIT ?", [n])
        return rows

    def row_count(self, table: str) -> int:
        if not self.table_exists(table):
            return 0
        with self._lock:
            return int(
                self._connection().execute(f"SELECT count(*) FROM {quote_ident(table)}").fetchone()[0]
            )

    def profile_table(self, table: str, *, sample: int = 5) -> dict:
        """Per-column profile via DuckDB's built-in SUMMARIZE (min/max/approx_unique/avg/
        null_percentage/quartiles) plus a few sample rows. Read-only; used to explain a table."""
        validate_ident(table)
        if not self.table_exists(table):
            return {"columns": [], "sample_rows": []}
        with self._lock:
            cur = self._connection().cursor()
            cur.execute(f"SUMMARIZE {quote_ident(table)}")
            cols = [d[0] for d in cur.description]
            stats = [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
        return {"columns": stats, "sample_rows": self.sample_rows(table, sample)}

    # ----- writes (serialized; the only RW path) --------------------------
    def _source_expr(self, cmd: LoadCommand) -> str:
        """The FROM-able source for a load: a Parquet reader, or a validated SELECT
        over existing DuckDB tables (transform load, kind=duckdb_query)."""
        if cmd.duckdb_sql:
            from upm_sql_tools.validate import assert_select_only

            assert_select_only(cmd.duckdb_sql, dialect="duckdb")
            return f"({cmd.duckdb_sql})"
        if not cmd.landing_path:
            raise ValueError("load command needs landing_path or duckdb_sql")
        return _pq(cmd.landing_path)

    def load(self, cmd: LoadCommand) -> LoadResult:
        """Load one Parquet file (or SELECT result) into the target table per its load
        mode, then bump the registry. Serialized by the lock; idempotent for
        full/upsert on replay."""
        with self._lock:
            con = self._connection()
            target = quote_ident(cmd.table)
            staging = quote_ident(f"{cmd.table}__staging")
            src = self._source_expr(cmd)
            self._mark_load_started(cmd.table)

            rows_written = int(con.execute(f"SELECT count(*) FROM {src}").fetchone()[0])

            try:
                if cmd.load_mode is LoadMode.FULL:
                    # staging -> atomic swap (DROP+RENAME inside one transaction)
                    con.execute(f"CREATE OR REPLACE TABLE {staging} AS SELECT * FROM {src}")
                    con.execute("BEGIN TRANSACTION")
                    con.execute(f"DROP TABLE IF EXISTS {target}")
                    con.execute(f"ALTER TABLE {staging} RENAME TO {quote_ident(cmd.table)}")
                    con.execute("COMMIT")

                elif cmd.load_mode is LoadMode.APPEND:
                    con.execute(f"CREATE TABLE IF NOT EXISTS {target} AS SELECT * FROM {src} WHERE 1=0")
                    con.execute("BEGIN TRANSACTION")
                    con.execute(f"INSERT INTO {target} SELECT * FROM {src}")
                    con.execute("COMMIT")

                elif cmd.load_mode is LoadMode.UPSERT:
                    if not cmd.key_columns:
                        raise ValueError("upsert requires key_columns")
                    keys = ", ".join(quote_ident(k) for k in cmd.key_columns)
                    con.execute(f"CREATE TABLE IF NOT EXISTS {target} AS SELECT * FROM {src} WHERE 1=0")
                    con.execute("BEGIN TRANSACTION")
                    con.execute(
                        f"DELETE FROM {target} WHERE ({keys}) IN (SELECT {keys} FROM {src})"
                    )
                    con.execute(f"INSERT INTO {target} SELECT * FROM {src}")
                    con.execute("COMMIT")
                else:  # pragma: no cover - exhaustive
                    raise ValueError(f"unknown load mode {cmd.load_mode}")
            except Exception:
                try:
                    con.execute("ROLLBACK")
                except Exception:  # noqa: BLE001
                    pass
                self._mark_load_failed(cmd.table)
                raise

            new_count = int(con.execute(f"SELECT count(*) FROM {target}").fetchone()[0])
            version = self._mark_load_succeeded(cmd, new_count)
            return LoadResult(
                table=cmd.table,
                rows_written=rows_written,
                row_count=new_count,
                table_version=version,
            )

    # ----- maintenance / backup (§12) -------------------------------------
    def checkpoint(self) -> None:
        """Flush the WAL into the main file and reclaim space (compaction)."""
        with self._lock:
            self._connection().execute("CHECKPOINT")

    def export_database(self, dest_dir: str) -> dict:
        """EXPORT DATABASE to a directory as Parquet + schema/load SQL (portable backup).

        The directory is created fresh; DuckDB writes schema.sql, load.sql and one Parquet
        per table — restorable on any DuckDB via IMPORT DATABASE. Serialized by the lock so
        the snapshot is consistent with in-flight loads.
        """
        with self._lock:
            con = self._connection()
            Path(dest_dir).mkdir(parents=True, exist_ok=True)
            norm = str(dest_dir).replace("\\", "/").replace("'", "''")
            con.execute(f"EXPORT DATABASE '{norm}' (FORMAT PARQUET)")
            tables = [r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
            ).fetchall()]
        return {"dest": str(dest_dir), "tables": tables, "table_count": len(tables)}

    def import_database(self, src_dir: str) -> dict:
        """IMPORT DATABASE from an export directory (recovery). Best run against a fresh
        analytics file — IMPORT issues CREATE TABLE, so pre-existing tables will conflict."""
        with self._lock:
            con = self._connection()
            norm = str(src_dir).replace("\\", "/").replace("'", "''")
            con.execute(f"IMPORT DATABASE '{norm}'")
            tables = [r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
            ).fetchall()]
        return {"src": str(src_dir), "tables": tables, "table_count": len(tables)}

# ----- process-wide singleton -------------------------------------------------
_GATEWAY = None
_GATEWAY_LOCK = threading.Lock()


def _build_gateway():
    engine = os.environ.get("UPM_ANALYTICS_ENGINE", "duckdb").lower()
    if engine == "clickhouse":
        from upm_dataplane.clickhouse import ClickHouseGateway

        return ClickHouseGateway(
            host=os.environ.get("UPM_CLICKHOUSE_HOST", "clickhouse"),
            port=int(os.environ.get("UPM_CLICKHOUSE_PORT", "8123")),
            username=os.environ.get("UPM_CLICKHOUSE_USER", "upm"),
            password=os.environ.get("UPM_CLICKHOUSE_PASSWORD", ""),
            database=os.environ.get("UPM_CLICKHOUSE_DATABASE", "upm"),
            secure=os.environ.get("UPM_CLICKHOUSE_SECURE", "0") in ("1", "true", "True"),
        )
    path = os.environ.get("UPM_DUCKDB_PATH", "./data/duckdb/analytics.duckdb")
    spatial = os.environ.get("UPM_DUCKDB_LOAD_SPATIAL", "0") in ("1", "true", "True")
    return DuckDBGateway(path, load_spatial=spatial)


def get_gateway():
    """Return the process-wide Gateway (shared by request handlers + load consumer).
    Engine selection: UPM_ANALYTICS_ENGINE=duckdb (default) | clickhouse."""
    global _GATEWAY
    if _GATEWAY is None:
        with _GATEWAY_LOCK:
            if _GATEWAY is None:
                _GATEWAY = _build_gateway()
    return _GATEWAY


def reset_gateway() -> None:
    global _GATEWAY
    with _GATEWAY_LOCK:
        if _GATEWAY is not None:
            _GATEWAY.close()
        _GATEWAY = None
