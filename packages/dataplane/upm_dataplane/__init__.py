"""upm-dataplane — the analytics Gateway (dual engine).

DuckDB (dev/local): the ONE process-local owner of the analytics file. Serializes writes
(staging -> atomic swap), fans out read-only queries, and keeps `table_registry`
(freshness) in lockstep (ADR-002).

ClickHouse (prod): same `AnalyticsGateway` surface against a clickhouse-server; concurrent
writers are fine, so the backend can scale horizontally. Select with
UPM_ANALYTICS_ENGINE=clickhouse.
"""

from upm_dataplane.base import AnalyticsGateway
from upm_dataplane.gateway import DuckDBGateway, get_gateway, reset_gateway

__all__ = ["AnalyticsGateway", "DuckDBGateway", "get_gateway", "reset_gateway"]
