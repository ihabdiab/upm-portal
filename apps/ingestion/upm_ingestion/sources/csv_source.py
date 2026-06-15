"""CSV source (§1.1 Option B). Reads an uploaded CSV via DuckDB read_csv_auto and writes
the (optionally column-pruned) rows to the Parquet landing zone. Full-load by nature.

Uses the encoding detected at inference time (stored on the Upload), so non-UTF-8 files
(e.g. Latin-1) load identically to how they previewed.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
from upm_shared.jobs import JobDefinition
from upm_sql_tools.identifiers import quote_ident

from upm_ingestion.inference import csv_reader, detect_encoding
from upm_ingestion.sources.base import ExtractResult


def _q(path: str) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


class CsvSource:
    def _upload(self, upload_id: str) -> tuple[str, str | None]:
        """Return (stored_path, detected_encoding) for the upload."""
        from upm_control_plane import session_scope
        from upm_control_plane.models import Upload

        with session_scope() as session:
            up = session.get(Upload, upload_id)
            if up is None:
                raise LookupError(f"upload {upload_id!r} not found")
            enc = (up.inferred_schema or {}).get("encoding")
            return up.stored_path, enc

    def _reader(self, con: duckdb.DuckDBPyConnection, path: str, encoding: str | None) -> str:
        p = _q(path)
        enc = encoding or detect_encoding(con, p)
        return csv_reader(p, enc)

    def extract(
        self,
        job: JobDefinition,
        *,
        watermark_value: str | None,
        landing_path: str,
        row_cap: int,
    ) -> ExtractResult:
        path, encoding = self._upload(job.source.upload_id)
        cols = list(job.source.columns)
        select = ", ".join(quote_ident(c) for c in cols) if cols else "*"

        Path(landing_path).parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect()
        try:
            reader = self._reader(con, path, encoding)
            con.execute(f"CREATE TABLE staging AS SELECT {select} FROM {reader} LIMIT {int(row_cap)}")
            n = int(con.execute("SELECT count(*) FROM staging").fetchone()[0])
            out = str(landing_path).replace("\\", "/")
            con.execute(f"COPY staging TO '{out}' (FORMAT PARQUET)")
        finally:
            con.close()

        return ExtractResult(
            landing_path=landing_path, rows_read=n, new_watermark=None, columns=cols
        )

    def preview(self, job: JobDefinition, *, n: int = 20) -> list[dict]:
        path, encoding = self._upload(job.source.upload_id)
        con = duckdb.connect()
        try:
            reader = self._reader(con, path, encoding)
            cur = con.execute(f"SELECT * FROM {reader} LIMIT {int(n)}")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r, strict=False)) for r in cur.fetchall()]
        finally:
            con.close()
