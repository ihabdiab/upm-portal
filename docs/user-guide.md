# UPM Platform — User Guide

A hands-on manual for **Builders** (people who bring data in and build dashboards) and
**Viewers** (people who read them), using the data you actually have:
`CS_CELL_SAMPLE.csv`, `PS_CELL_SAMPLE.csv`, and `sites.csv`.

> **Fastest way to see it working:** run the two demo commands, then explore the result, then
> come back and do it yourself through the UI.
> ```bash
> uv run upm cs-demo     # loads CS data + a CS dashboard
> uv run upm geo-demo    # loads CS + sites, joins them, builds a MAP dashboard (30 sites)
> uv run uvicorn upm_backend.main:app --port 8000      # API
> cd apps/frontend && npm install && npm run dev       # UI at http://localhost:5173
> ```
> Log in as **admin@upm.com / admin12345** and open the **"CS Sites Map (geospatial)"** and
> **"CS Cell KPIs (real data)"** dashboards to see finished examples.

---

## 0. Logging in & roles

Three demo users (all password = role + `12345`, e.g. `builder12345`):

| User | Can do |
|---|---|
| `viewer@upm.com` | View dashboards they're granted (read-only). |
| `builder@upm.com` | Everything a viewer can + **Ingest, Jobs, Connections, Explore, Dashboard Builder**. |
| `admin@upm.com` | Everything + user/project management. |

The top navigation only shows what your role allows. The rest of this guide is for **Builders**.

---

## 1. Bring data in — the **Ingest** menu (three doors)

Whatever door you use, the result is the same: a **job** that materializes a **DuckDB table**,
which then shows up in the **Catalog** and is usable in dashboards. Click **Ingest** in the nav.

### Door A — CSV upload  *(use this to load the PS file)*

1. **Ingest → "CSV file"** tab → **Choose CSV file** → pick `PS_CELL_SAMPLE.csv`.
2. The platform **infers the schema** automatically: delimiter, header, each column's type, the
   encoding (it even handles non-UTF-8 files like `sites.csv`), and a row-count estimate. You'll
   see a preview of the first rows.
3. Optionally untick columns you don't need (the PS file is wide — ~150 columns).
4. Set **Target table** (e.g. `ps_cell`) and **Load mode** (`full refresh` for a one-off file).
5. Click **Create job & load now**. Done — `ps_cell` is now in the Catalog and queryable.

*Tip:* the same flow loads the CS file (`CS_CELL_SAMPLE.csv` → `cs_cell`) and the geo file
(`sites.csv` → `sites`).

### Door B — From a saved connection (Oracle / Postgres / MySQL / MSSQL)

1. First create the connection: **Connections → New connection** → choose the type, fill host/
   port/database/user/password (credentials are **encrypted at rest**), click **Test** → save.
2. **Ingest → "From connection"** → pick the connection → pick a table (the platform introspects
   it) → review the inferred columns + preview → set target table + load mode → create the job.

### Door C — DuckDB SQL (transform an existing table into a new one)

Use this when the data is **already in DuckDB** and you want a derived table.

1. **Ingest → "DuckDB SQL"** → write a `SELECT` over existing tables (it's validated as
   read-only, single-statement). Example — average PS latency per region:
   ```sql
   SELECT "REGION", avg("LATENCY_MS") AS avg_latency
   FROM "ps_cell" GROUP BY "REGION"
   ```
2. **Preview** to check the result, then save it as a job with a target table (e.g.
   `ps_latency_by_region`). The Gateway runs the query and materializes the table.

---

## 2. See what's loaded — **Catalog**

**Catalog** lists every table with its **row count**, **last load time**, and a **freshness**
state. Click a table to see its columns/types and a sample. This is the menu of "sources" you can
build dashboards on.

---

## 3. Schedule & rerun — **Jobs**

Every ingest creates a **job**. On the **Jobs** page you can:
- **Run now** (re-pull/re-build immediately),
- **Edit** the schedule (e.g. hourly) or source,
- expand **Runs** to see history: rows read/written, status, timestamps,
- **Delete** (the loaded table is left intact).

This is how a one-off upload becomes an automated, repeatable feed — config, not code.

---

## 4. Build a dashboard — a real worked example

Goal: **"Average PS throughput by region"** as a bar chart. **Dashboards → New dashboard.**

1. Name it, pick a **Project**.
2. On the first widget: **Type = bar**, **Table = `ps_cell`**.
3. Now the key decision — **how to turn many rows into one bar per region.** The `ps_cell` table
   has many rows (one per cell) sharing the same region, so you must tell SQL how to *collapse*
   them. The builder shows **two ways**:
   - **Raw columns** — use only when the table is *already* one row per point (e.g. one row per
     hour). Not the case here.
   - **Aggregations + Group by** — *this* case. Add an aggregation **`avg`** of a throughput
     column (whatever the PS inference showed, e.g. `THROUGHPUT_MBPS`) named `throughput`, and set
     **Group by = `REGION`**. That means "one bar per region, height = average over its cells."
4. The **Visualization** fields auto-fill (`X = REGION`, `Y = throughput`) — override only if you
   want. For a bar you can also toggle **stacked**; for pie, **donut**; for a line over time, set
   a second group-by (e.g. a time column) as the **series**.
5. **Live preview** renders on the right. Flip **"view result as table"** to see the exact rows
   the query returns — handy for deciding which chart fits. The **ⓘ** button on any widget shows
   the structured query **and the exact SQL** that ran.
6. **Add widget** for more, then **Save**.

**Chart types available** (ECharts): line, bar (grouped/stacked), area, pie/donut, scatter,
heatmap, gauge, radar, funnel, boxplot, treemap, sunburst, plus KPI tiles, tables, and maps.

**Quick rules of thumb**
- *KPI tile* = 1 aggregation, no group-by (one number).
- *Bar / pie* = 1 aggregation + 1 group-by.
- *Line over time* = aggregation + group-by a time column (+ optional second group-by as series).
- *Gauge* = 1 value (set min/max). *Heatmap* = X category + Y category + a value.
- *Boxplot* = raw columns (a category + a numeric), not aggregated.
- *Table* = anything.

---

## 5. Explore on a map — **Explore** (geospatial)

This is where you turn KPIs + coordinates into a map, decide what matters, then **automate** it.
The CS/PS tables have a `SITE` column; `sites.csv` has `SITE_ID` + `LATITUDE`/`LONGITUDE`. We join
them. (Prerequisite: load `cs_cell` and `sites` — `uv run upm geo-demo` does it, or use Ingest.)

1. **Explore** in the nav → mode **"Join KPIs ↔ geo table"**.
2. **KPI / base table = `cs_cell`**, **Geo table = `sites`**.
3. **Base join key = `SITE`**, **Geo join key = `SITE_ID`**.
4. **Lat (geo) = `LATITUDE`**, **Lon (geo) = `LONGITUDE`**.
5. **Metric (base) = `TRAFFIC_3G`**, **Agg = `sum`** (color/size the points by traffic).
6. Choose **Points** or **Heatmap**, click **Preview on map**. You'll see the SQL it built and the
   live map (no map tiles needed — it falls back to a dark canvas; set a basemap to get streets).
7. **Save & automate:** name a **Target geo table** (e.g. `cs_cell_geo`), pick a **Project** and a
   **dashboard name**, click **Create job + map dashboard**. This does two things:
   - creates a **`duckdb_query` transform job** that materializes the geo table (so it refreshes on
     a schedule — that's the "automate the cycle" part), and
   - creates a **dashboard with a map widget** bound to it.

You're taken to the new dashboard. That's the full loop: **explore → decide → build → automate.**

> **Maps & the basemap:** maps render with MapLibre + deck.gl. With no basemap configured, points
> draw on a dark canvas (works fully offline / air-gapped). To show real streets, set
> `UPM_BASEMAP_STYLE_URL` to a MapLibre style URL (hosted for internet sites, or a self-hosted tile
> server for air-gapped). See [orientation.md](orientation.md) §7.

---

## 6. Quick reference

**Where data lives** (dev): control plane → `control.sqlite3`; KPI tables → `data/duckdb/
analytics.duckdb`; uploaded files → `data/uploads/`; Parquet landing/replay → `data/landing/`.
(Prod: Postgres + the same DuckDB file on a shared volume. See [orientation.md](orientation.md).)

**Peek at the data directly**
```bash
# tables + a sample
uv run python -c "import duckdb; c=duckdb.connect('data/duckdb/analytics.duckdb', read_only=True); print(c.execute('SHOW TABLES').fetchall())"
# or just use the Catalog page, or http://localhost:8000/docs for the API
```

**Reset and start fresh**
```bash
rm -f control.sqlite3 && rm -rf data/        # PowerShell: Remove-Item control.sqlite3, data -Recurse -Force
uv run upm geo-demo                          # rebuild the demos
```

**The demo commands**
- `upm cs-demo` — load real CS data + a CS KPI dashboard.
- `upm geo-demo` — load CS + sites, join to coordinates, build a **map** dashboard.
- `upm load-csv <file> <table>` — ingest any CSV end-to-end from the command line.

**More docs:** [orientation.md](orientation.md) (run modes, commands, DevOps handoff, ClickHouse
analysis) · [how-it-all-works.md](how-it-all-works.md) (architecture tour) ·
[milestones/](milestones/) (what shipped when).
