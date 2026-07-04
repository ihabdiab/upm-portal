"""ClickHouseGateway tests.

Unit tests run against a stub client (no server): DDL/statement generation, Arrow type
mapping, profile SQL assembly, readonly enforcement on reads.

Integration tests mirror test_gateway.py against a live ClickHouse; they are marked
`clickhouse` and skipped unless UPM_TEST_CLICKHOUSE_HOST is set
(e.g. `docker compose --profile clickhouse up -d clickhouse` then set it to localhost).
"""

from __future__ import annotations

import os

import duckdb
import pytest
from upm_dataplane.clickhouse import ClickHouseGateway, _arrow_to_ch

# ----- unit: arrow -> clickhouse types -------------------------------------------

def test_arrow_type_mapping():
    import pyarrow as pa

    assert _arrow_to_ch(pa.int64()) == "Nullable(Int64)"
    assert _arrow_to_ch(pa.uint16()) == "Nullable(UInt16)"
    assert _arrow_to_ch(pa.float32()) == "Nullable(Float32)"
    assert _arrow_to_ch(pa.float64()) == "Nullable(Float64)"
    assert _arrow_to_ch(pa.bool_()) == "Nullable(Bool)"
    assert _arrow_to_ch(pa.string()) == "Nullable(String)"
    assert _arrow_to_ch(pa.date32()) == "Nullable(Date32)"
    assert _arrow_to_ch(pa.timestamp("us")) == "Nullable(DateTime64(6))"
    assert _arrow_to_ch(pa.decimal128(10, 2)) == "Nullable(Decimal(10, 2))"


# ----- unit: statement generation via a stub client -------------------------------

class _StubResult:
    def __init__(self, column_names=(), result_rows=()):
        self.column_names = list(column_names)
        self.result_rows = [tuple(r) for r in result_rows]


class _StubClient:
    """Records commands/queries; answers table_exists/counts just enough for load()."""

    def __init__(self):
        self.commands: list[str] = []
        self.queries: list[tuple[str, object, dict | None]] = []
        self.existing_tables: set[str] = set()
        self.arrow_inserts: list[str] = []

    def command(self, sql, **kw):
        self.commands.append(sql)
        return ""

    def query(self, sql, parameters=None, settings=None, **kw):
        self.queries.append((sql, parameters, settings))
        if "system.tables" in sql:
            table = (parameters or [""])[0]
            return _StubResult(["1"], [(1,)] if table in self.existing_tables else [])
        if "system.columns" in sql:
            return _StubResult(["name", "type"], [("cell_id", "Nullable(String)"),
                                                  ("traffic", "Nullable(Float64)")])
        if "count(" in sql:
            return _StubResult(["n"], [(2,)])
        return _StubResult([], [])

    def insert_arrow(self, table, arrow, **kw):
        self.arrow_inserts.append(table)

    def close(self):
        pass


@pytest.fixture()
def stub_gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'c.sqlite3'}")
    from upm_control_plane import reset_engine
    from upm_control_plane.bootstrap import init_db

    reset_engine()
    init_db()
    stub = _StubClient()
    gw = ClickHouseGateway(host="x", port=8123, username="u", password="", database="upm",
                           client=stub)
    yield gw, stub
    reset_engine()


def _parquet(path):
    con = duckdb.connect()
    con.execute("CREATE TABLE t (cell_id VARCHAR, ts BIGINT, traffic DOUBLE)")
    con.execute("INSERT INTO t VALUES ('A', 1, 10.0), ('B', 1, 20.0)")
    p = str(path).replace("\\", "/")
    con.execute(f"COPY t TO '{p}' (FORMAT PARQUET)")
    con.close()
    return str(path)


def test_reads_are_readonly(stub_gateway):
    gw, stub = stub_gateway
    gw.execute_read("SELECT count(*) AS n FROM t")
    sql, _params, settings = stub.queries[-1]
    assert settings == {"readonly": 1}


def test_full_load_new_table_renames_staging(tmp_path, stub_gateway):
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand

    gw, stub = stub_gateway
    p = _parquet(tmp_path / "r.parquet")
    res = gw.load(LoadCommand(run_id="r", table="t1", landing_path=p, load_mode=LoadMode.FULL))
    assert res.table_version == 1
    creates = [c for c in stub.commands if c.startswith("CREATE TABLE")]
    assert creates and 'Nullable(String)' in creates[0] and "MergeTree" in creates[0]
    assert stub.arrow_inserts == ["t1__staging"]
    assert any(c.startswith('RENAME TABLE "t1__staging" TO "t1"') for c in stub.commands)
    assert not any("EXCHANGE" in c for c in stub.commands)


def test_full_load_existing_table_exchanges(tmp_path, stub_gateway):
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand

    gw, stub = stub_gateway
    stub.existing_tables.add("t1")
    p = _parquet(tmp_path / "r.parquet")
    gw.load(LoadCommand(run_id="r", table="t1", landing_path=p, load_mode=LoadMode.FULL))
    assert any(c == 'EXCHANGE TABLES "t1__staging" AND "t1"' for c in stub.commands)


def test_upsert_creates_replacing_merge_tree_and_optimizes(tmp_path, stub_gateway):
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand

    gw, stub = stub_gateway
    p = _parquet(tmp_path / "r.parquet")
    gw.load(LoadCommand(run_id="r", table="t1", landing_path=p, load_mode=LoadMode.UPSERT,
                        key_columns=["cell_id", "ts"]))
    create = next(c for c in stub.commands if "ReplacingMergeTree" in c)
    assert '_upm_loaded_at' in create and 'ORDER BY ("cell_id", "ts")' in create
    assert any(c.startswith('OPTIMIZE TABLE "t1" FINAL') for c in stub.commands)


def test_transform_load_validates_clickhouse_sql(stub_gateway):
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand
    from upm_sql_tools.validate import SqlValidationError

    gw, stub = stub_gateway
    with pytest.raises(SqlValidationError):
        gw.load(LoadCommand(run_id="r", table="t2", duckdb_sql="DROP TABLE x",
                            load_mode=LoadMode.FULL))
    gw.load(LoadCommand(run_id="r", table="t2", duckdb_sql="SELECT 1 AS a",
                        load_mode=LoadMode.FULL))
    assert any("AS SELECT 1 AS a" in c for c in stub.commands)


def test_profile_sql_shapes_summarize_keys(stub_gateway):
    gw, stub = stub_gateway
    stub.existing_tables.add("t1")
    prof = gw.profile_table("t1", sample=0)

    def fake_profile_row(sql, parameters=None, settings=None, **kw):
        return _StubResult(["__n", "u0", "np0", "u1", "np1", "mn1", "mx1", "av1"],
                           [(2, 2, 0.0, 2, 0.0, 10.0, 20.0, 15.0)])

    # Shape check against the stub's generic count answer:
    assert {"column_name", "column_type", "approx_unique", "null_percentage",
            "min", "max", "avg"} <= set(prof["columns"][0].keys())
    profile_sql = next(q for q, _, _ in stub.queries if "uniq(" in q)
    assert "countIf(" in profile_sql and "accurateCastOrNull" in profile_sql


# ----- integration (live ClickHouse) ----------------------------------------------

CH_HOST = os.environ.get("UPM_TEST_CLICKHOUSE_HOST")


@pytest.fixture()
def live_gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("UPM_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'c.sqlite3'}")
    from upm_control_plane import reset_engine
    from upm_control_plane.bootstrap import init_db

    reset_engine()
    init_db()
    gw = ClickHouseGateway(
        host=CH_HOST, port=int(os.environ.get("UPM_TEST_CLICKHOUSE_PORT", "8123")),
        username=os.environ.get("UPM_TEST_CLICKHOUSE_USER", "default"),
        password=os.environ.get("UPM_TEST_CLICKHOUSE_PASSWORD", ""),
        database=os.environ.get("UPM_TEST_CLICKHOUSE_DATABASE", "default"),
    )
    for t in ("hybrid_cs_cell", "hybrid_cs_cell__staging", "t1", "t1__staging"):
        gw._command(f'DROP TABLE IF EXISTS "{t}"')
    yield gw, tmp_path
    for t in ("hybrid_cs_cell", "hybrid_cs_cell__staging", "t1", "t1__staging"):
        gw._command(f'DROP TABLE IF EXISTS "{t}"')
    gw.close()
    reset_engine()


@pytest.mark.clickhouse
@pytest.mark.skipif(not CH_HOST, reason="UPM_TEST_CLICKHOUSE_HOST not set")
def test_live_full_then_upsert_is_idempotent(live_gateway):
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand

    gw, tmp = live_gateway
    p1 = tmp / "run1.parquet"
    _parquet(p1)
    res = gw.load(LoadCommand(run_id="r1", table="hybrid_cs_cell", landing_path=str(p1),
                              load_mode=LoadMode.FULL))
    assert res.row_count == 2 and res.table_version == 1

    p2 = tmp / "run2.parquet"
    con = duckdb.connect()
    con.execute("CREATE TABLE t (cell_id VARCHAR, ts BIGINT, traffic DOUBLE)")
    con.execute("INSERT INTO t VALUES ('B', 1, 25.0), ('C', 2, 30.0)")
    con.execute(f"COPY t TO '{str(p2).replace(chr(92), '/')}' (FORMAT PARQUET)")
    con.close()

    # FULL created a plain MergeTree; drop and rebuild via UPSERT from scratch so the
    # engine is ReplacingMergeTree (documented: mode changes need a fresh table).
    gw._command('DROP TABLE "hybrid_cs_cell"')
    cmd1 = LoadCommand(run_id="r1b", table="hybrid_cs_cell", landing_path=str(p1),
                       load_mode=LoadMode.UPSERT, key_columns=["cell_id", "ts"])
    gw.load(cmd1)
    cmd2 = LoadCommand(run_id="r2", table="hybrid_cs_cell", landing_path=str(p2),
                       load_mode=LoadMode.UPSERT, key_columns=["cell_id", "ts"],
                       watermark_value="2")
    gw.load(cmd2)
    assert gw.row_count("hybrid_cs_cell") == 3  # A, B(updated), C
    gw.load(cmd2)  # replay => idempotent
    assert gw.row_count("hybrid_cs_cell") == 3

    _, rows = gw.execute_read(
        'SELECT "cell_id", "traffic" FROM "hybrid_cs_cell" WHERE "cell_id" = %s', ["B"])
    assert rows == [{"cell_id": "B", "traffic": 25.0}]


@pytest.mark.clickhouse
@pytest.mark.skipif(not CH_HOST, reason="UPM_TEST_CLICKHOUSE_HOST not set")
def test_live_registry_profile_and_backup(live_gateway, tmp_path):
    from upm_control_plane import session_scope
    from upm_control_plane.models import TableRegistry
    from upm_shared.enums import LoadMode
    from upm_shared.loadcmd import LoadCommand

    gw, tmp = live_gateway
    p = tmp / "r.parquet"
    _parquet(p)
    gw.load(LoadCommand(run_id="r", table="t1", landing_path=str(p), load_mode=LoadMode.FULL))

    with session_scope() as s:
        reg = s.get(TableRegistry, "t1")
        assert reg.row_count == 2 and reg.last_load_status == "success"
        assert reg.table_version == 1 and "cell_id" in reg.schema_json

    prof = gw.profile_table("t1")
    names = {c["column_name"] for c in prof["columns"]}
    assert {"cell_id", "traffic"} <= names
    assert len(prof["sample_rows"]) == 2

    out = gw.export_database(str(tmp_path / "backup"))
    assert "t1" in out["tables"]
    gw._command('DROP TABLE "t1"')
    back = gw.import_database(str(tmp_path / "backup"))
    assert "t1" in back["tables"] and gw.row_count("t1") == 2
