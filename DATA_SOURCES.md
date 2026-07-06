---
title: Data Sources
tags:
  - reference
  - data-sources
aliases:
  - Data Catalog
  - Source Systems
  - KPI Reference
---

# Data Sources — Etisalat Egypt (e&) RAN & Transmission

> [!abstract] What this is
> A reference for the AI assistant describing the source systems, the crawled schema
> documentation, and the RAN performance KPI sample tables available to the platform. Use it to
> ground answers about telecom KPIs, to pick the right table/grain for a question, and to explain
> acronyms. Operator: **Etisalat Egypt (e&)**; network host seen in the crawl:
> `newnim-scan.EG01.Etisalat.net`. Technology in the samples is **4G / LTE** (with VoLTE and
> 5G NSA / EN-DC counters), plus **microwave/transmission** performance.

There are two kinds of material here: (1) **crawled Oracle schema documentation** (three databases,
exported as Markdown with frontmatter + DDL — a knowledge base *about* the data model), and
(2) **KPI sample tables** (CSV extracts — the actual performance data to analyze).

---

## 1. Source systems (crawled Oracle schemas)

Each schema was crawled into a folder tree: a `_INDEX.md` (object list), a `_SCHEMA_META.md`
(host/counts), and one Markdown file per object under `Tables/`, `Views/`, `Procedures/`. Every
object file has YAML frontmatter (`db`, `schema`, `object_type`, `last_ddl`, `estimated_rows`,
`ancestors`, `descendants`), a **Columns** table (name / type / nullable / comment), **Sample
Data**, and the full **DDL**. Object names are Obsidian `[[wikilinks]]`, so the crawl is itself a
navigable vault.

### 1.1 NEWNIMDB · schema `ACTIVITIES` — Network Inventory & Operations (NIM)
The operations / site-lifecycle and network-inventory database (product family: NIM / Optima
inventory + workflow). It is **not** RAN performance — it is the system of record for sites,
activities, change requests, and transmission-network inventory.

- **Scale**: ~761 tables, 135 views, 66 functions, 43 packages, 37 procedures (986 objects crawled).
- **Key table families** (by prefix / theme):
  - **Site & activity lifecycle**: `ACTIVITY_*`, `SITE_ACTION_*`, `SITE_STATUS_REPORT_*`,
    `CELL_STATUS_REPORT_*`, `S_ACTION_*` (RAN / power / TD / TX-planning / civil actions), `PM_*`
    (preventive maintenance), `TD_*` (technical), `NAS_*` (new access sites acquisition).
  - **Change / incident management**: `HPSM_*` (HP Service Manager change requests — open/closed/
    review/hourly snapshots), `CORE_CR_*`, `SYN_ACTION_*` / `SYNERGY_*` (Synergy workflow),
    `SC_*` (site care), `SAMA_*`, `BA_*`, `EMS_*` (per-team action/status/user tables).
  - **Transmission network inventory** (Aircom/TEOCO "Connected" style topology): `CARRIER_*`,
    `PATH_*`, `TOPOLOGY_*`, `ROUTING*`, `NODES*`, `FPATH*`, `RT_*`, `DIAGRAM_*`, `SYSTEMS`.
  - **Automation / RPA**: `RPA*` packages, `T_RPA_CR_REVIEW_*`, `WO_*` (workflow/registrar engine),
    `DO_AUTOMATION_*`.
  - **App / security plumbing**: `ORA_ASPNET_*` (ASP.NET membership), `USERS_REC`, `*_TEAMS_REC`,
    `LICENSE*`, `XAI_AUDIT_TRAIL*`.
- **Notable views**: `V_ERM_TELECOM_DEPLOYMENT*`, `V_ERM_RETENTION_REPORT*` (per-region: `_CAI`,
  `_DEL`, `_ALX`, `_UPP`, `_SIN`, `_HUB`), `S_EXECUTIVE_DASHBOARD*`, `SITESTATUS_WEEKLY_REPORT`,
  `NAS_WEEKLY_*`, `V_NETWORK_REGIONS_HR`.

### 1.2 OPTPROD · schema `ERICSSON_TXM` — Ericsson microwave / transmission performance
Transmission (TXM = transmission) performance for **Ericsson MINI-LINK** microwave and Ethernet/WAN.

- **Scale**: ~206 tables, 99 views, 4 functions, 4 procedures.
- **Key families**:
  - **G826 error performance** (ITU-T G.826): `G826*` with metrics `ES` (errored seconds),
    `SES` (severely errored seconds), `BBE` (background block errors), `UAS` (unavailable seconds),
    plus `_DY / _WK / _MO / _HR` rollups and `_DST` / `_EXT` (distinct / external) variants.
  - **Link inventory & utilization**: `CM_MINI_LINK_*`, `ALL_ERICSSON_LINKS`, `ERIC_LINK_UTIL*`,
    `UTIL_MW_LINK_LAST_7D_*`, `UTIL_ETH_LINK_LAST_7D_*`, `MISSING_LINKS_MAX_UTIL*`.
  - **Ethernet/WAN bandwidth & traffic**: `WAN_ETH_BAND_(RX|TX)_*`, `LAN_ETH_BAND_*`,
    `WAN_ETH_TRAFFIC_*`, `WAN_ETH_DELAY*`, `ETH_UTIL_DY`.
  - **RF / radio**: `RFINPUTPOWER*`, `TN_RFINPUTPOWER*`, `RADIO_RS*`, `MW_UTIL_DY*`.
  - **SNMP counters**: `UTIL_CNTR_SNMP_STATS_*`.
- **Common columns**: `DATETIME`, `NEID` (network-element id), `OBJECT`, `NEALIAS`, `NETYPE`.

### 1.3 OPTPROD · schema `HUAWEI_TXM` — Huawei microwave / transmission performance
The Huawei counterpart of §1.2 (same OPTPROD database, Huawei transmission network elements).

- **Scale**: ~251 tables, 49 views, 1 function, 17 procedures. Same G826 / utilization / Ethernet
  modeling as the Ericsson schema, for Huawei NEs.

---

## 2. RAN KPI sample tables (the CSVs to analyze)

These are the performance-management (PM) extracts — the primary data for KPI questions. All are
**daily** unless noted, and share the LTE KPI vocabulary in §3.

### 2.1 Naming convention
```
T_<VENDOR>_LTE_<GRAIN>_KPIS_DAY_<REGION>.csv
```
- **VENDOR**: `E` = Ericsson · `H` = Huawei · `N` = Nokia · `Z` = ZTE.
- **GRAIN** (aggregation level): `ECELL` (per eNodeB cell) · `SECTOR` · `SITE` · `QISM`
  (district/precinct — Arabic *qism*, an Egyptian administrative unit) · `NTRA` (planning area,
  keyed by `NTRA_AREA` within a `REGION`) · `REGION`.
- **REGION**: `CAI` = Cairo · `DEL` = Delta. (Other e& region codes seen in NIM views:
  `ALX` Alexandria, `UPP` Upper Egypt, `SIN` Suez/Canal, `HUB`, `OC`.)

> [!note] Grain = row identity
> - `ECELL` → keyed by `CELL_NAME` (+ `SITE`, `REGION`, `DATE_ID`).
> - `SITE` → `SITE_NAME`. `SECTOR` → sector. `REGION` → `REGION`. `QISM` → `QISM`.
>   `NTRA` → `REGION` + `NTRA_AREA`.
> - Every table has `DATE_ID` (day) and usually a `DATE_ID_2`. The busy-hour table also has
>   `HOUR_ID`.

### 2.2 The vendor × grain matrix (28 daily KPI files)
| Grain | Ericsson (E) | Huawei (H) | Nokia (N) | ZTE (Z) |
|---|:---:|:---:|:---:|:---:|
| ECELL (cell) | CAI, DEL | CAI, DEL | CAI, DEL | CAI, DEL |
| SECTOR | CAI, DEL | — | — | — |
| SITE | CAI, DEL | CAI, DEL | — | — |
| QISM (district) | CAI, DEL | CAI, DEL | — | — |
| NTRA (area) | CAI, DEL | — | — | — |
| REGION | CAI, DEL | CAI, DEL | — | — |

Ericsson has the fullest coverage (all six grains); Huawei covers ECELL/SITE/QISM/REGION; Nokia
and ZTE provide ECELL only. All vendor/grain files share the same ~150-column LTE KPI schema
(see §3); the leading columns differ only by the grain key.

### 2.3 Support / summary tables (not the T_<vendor> pattern)
- **`T_4G_CELL_BH.csv`** — 4G **busy-hour** per cell (hourly grain): `DATE_ID, HOUR_ID, CELL_NAME`
  + `DL_TRAFFIC_GB, UL_TRAFFIC_GB, DL_THROUGHPUT, UL_THROUGHPUT, DL_PRB_UTI, CCE_UTI,
  VOLTE_DL_TRAFFIC_ERL/MB, AVG_ACTIVE_UE_DL, PRB_DL_AVAILABLE, CQI_AVERAGE,
  MIMO_RANK_2/3/4_PERCENTAGE`.
- **`T_4G_CONTINUITY_DAY_{NETWORK,REGION,SITE}.csv`** — 4G **service continuity / device mix**:
  `DATE_ID, SITE_NAME/REGION, TRAFFIC_4G_ON_4G_HAND_SET, TRAFFIC_TOTAL_ON_4G_HAND_SET,
  TRAFFIC_TOTAL_ON_ALL_HAND_SET, CONTINUITY_4G, HANDSET_4G_TRAFFIC_PERCENTAGE, SUBS_4G,
  SUBS_TOTAL, TERMINAL_PENETRATION_4G` (available at network / region / site grain).
- **`T_4G_BAD_THROUGHPUT_TARGET.csv`** — a tiny threshold table: `MONTH, TARGET` (the
  bad-throughput target line to compare cell/site throughput against).

---

## 3. LTE KPI dictionary (columns in the `T_<vendor>_LTE_*` tables)

The per-cell/site/region files carry ~150 columns. Grouped by theme (exact column names in
CAPS). Rates/percentages are `_PER` / `_SR` / `_RATE`; `_N` / `_D` suffixes are the numerator /
denominator behind a ratio (useful for correct roll-ups — sum N and D, then divide, rather than
averaging the ratio).

- **Traffic (volume)**: `DL_TRAFFIC_GB`, `UL_TRAFFIC_GB`, `DL_TRAFFIC_MB`, `UL_TRAFFIC_MB`,
  `DL_Mac_Layer_Traffic(GB)`, `DLTRAFFIC_MB_CA` (carrier aggregation).
- **Throughput (speed)**: `PDCP_CELL_DL_THROUGHPUT_KBPS`, `PDCP_CELL_UL_THROUGHPUT_KBPS`,
  `MAC_CELL_DL_THROUGHPUT_KBPS`, `UE_PDCP_DL/UL_THROUGHPUT_KBPS`, `DL_UE_THROUGHPUT_CA`,
  `UE_DL_LATENCY_MS`. Throughput distribution buckets: `LESS_THAN_1MBS`, `BETWEEN_1MBS_5MBS`, …
  `ABOVE_THAN_150MBS`, `ALL_SAMPLES`.
- **Accessibility (setup success)**: `RRC_SR` (RRC setup success rate), `INTIAL_ERAB_ESTAB_SR`,
  `ERAB_SETUP_SR`, `RAB_SR`, `SSSR_ADDED_ERAB` / `ERAB_ADDED_SSSR`, `CBRA_SR` / `CFRA_SR`
  (contention-based / -free random access), `OVERALL_4G_E2E_ESTABLISHMENT_SR`. Licensing rejects:
  `RRC_FAIL_LIC_REJ_RATE`, `INTIAL_ERAB_FAILURE_LIC_REJ`.
- **Retainability (drop)**: `ERAB_RETAINABILITY_PER` / `ERAB_RETAINABILITY` (+ `_N`/`_D`),
  `PAGING_DISCARD_RATE`, `DL_PACKET_LOSS` (+ `_N`/`_D`).
- **Availability**: `AVAILABILITY`, `PMCELLDOWNTIMEAUTO`, `PMCELLDOWNTIMEMAN`, `CELL_STATUS`.
- **Mobility / handover**: `INTRAHO_EXEC_SR` / `INTRAHO_PREP_SR`, `INTERHO_EXEC_SR` /
  `INTERHO_PREP_SR`, `PMCELLHOEXEATTLTEINTRAF` / `PMCELLHOPREPATTLTEINTRAF`, `A2/A3/B2` event
  reports (`A3_REPORTS`, `B2_REPORTS`, `A2_MCPC_ON/OFF`), `MISSING_NEIGHBORS`,
  `PS_4G_3G_HO_SR`, `SC_LTE_WCDMA_PER` (service continuity to 3G).
- **Radio quality**: `CQI1_AVG` / `CQI2_AVG` (channel quality indicator), `SINRPUSCHDISTR_FINAL` /
  `SINRPUCCHDISTR_FINAL`, `RTWP_AVG` (received total wideband power / UL noise),
  HARQ NACK ratios (`HARQ_NACK_RATIO`, per-modulation `NACK_QPSK/16QAM/64QAM_DL/UL_RATIO`,
  `RLC_NACK_RATIO`), modulation mix (`DL_QPSK/16QAM/64QAM_PERCENTAGE`, UL equivalents),
  MIMO (`MIMO_OL/CL_PERCENTAGE`, `MIMO_RANK_2/3/4_PERCENTAGE`).
- **Resource utilization**: `PRB_DL/UL_MEAN_UTILIZATION`, `PRB_DL/UL_MAX_UTILIZATION`,
  `CCE_MEAN/MAX_PDCCH_UTILIZATION` (control-channel), `AVG_ACTIVE_UE_DL/UL`,
  `AVG_UE_NO_RRC_CONNECTED`, `PEAK_UE_NO_RRC_CONNECTED`, `AVG_TRAFFIC_PER_UE_DL/UL_MB`,
  `DRX_TIME`.
- **VoLTE / voice**: `VOLTE_DL/UL_TRAFFIC_MB`, `VOLTE_DL_TRAFFIC_ERL`, `VOLTE_CDR` (call drop
  rate, +`_N`/`_D`), `VOLTE_PACKET_LOSS_DL/UL`, `VOIP_INTEGRITY_PER`, `VOIP_QUALITY_RATE_CELL`,
  `CSFB_SR` (circuit-switched fallback), `SRVCC_E2E_SR` / `SRVCC_EXEC_SR` / `SRVCC_PREP_SR`
  (single-radio voice call continuity to 3G).
- **Signaling**: `RRC_SIGNALING_PERCENTAGE`, `RRC_SIGNAL_PER_CONNECTED_USER`,
  `ENB_CSFB_RELEASES`, `IFINERRORS` / `IFOUTERRORS`.
- **5G NSA / EN-DC** (4G anchor carrying 5G): `DL_ENDC_TRAFFIC_GB_PDCP`, `UL_ENDC_TRAFFIC_GB_PDCP`,
  `DL_4G_ENDC_USER_TRAFFIC`, `UL_4G_ENDC_USER_TRAFFIC`.
- **Other keys/dims**: `BAND` (frequency band, ECELL only), `REGION`, `SITE`, `CELL_NAME`.

## 4. Transmission KPI dictionary (Ericsson/Huawei TXM schemas)
- **G826 (ITU-T)**: `ES` errored seconds · `SES` severely errored seconds · `BBE` background
  block errors · `UAS` unavailable seconds · `BB` · `ATVAL`. Availability is derived from
  UAS/period. Grain: per NE (`NEID`, `OBJECT`, `NEALIAS`, `NETYPE`) with `_DY/_WK/_MO/_HR` rollups.
- **Utilization**: microwave and Ethernet/WAN band/traffic RX/TX, link delay, "last 7 days"
  max-utilization link lists, missing-link detection.

---

## 5. How the assistant should use this

> [!tip] Picking a table
> - "Which **cells** are worst on drop/throughput in Cairo?" → `T_<vendor>_LTE_ECELL_KPIS_DAY_CAI`.
> - "**Region** trend for DL traffic" → `T_<vendor>_LTE_REGION_KPIS_DAY_<region>`.
> - "**Busy-hour** load / PRB utilization" → `T_4G_CELL_BH`.
> - "4G **adoption / device penetration**" → `T_4G_CONTINUITY_DAY_{NETWORK|REGION|SITE}`.
> - Vendor matters: pick `E`/`H`/`N`/`Z` to match the equipment, or compare across vendors.

- **Roll up ratios correctly**: for any `_PER`/`_SR`/`CDR` with `_N`/`_D` columns, aggregate the
  numerator and denominator separately, then divide. Don't average a percentage across cells.
- **Higher-is-better**: traffic, throughput, `*_SR`, `RETAINABILITY`, `AVAILABILITY`, CQI, MIMO
  rank. **Lower-is-better**: `*_CDR`, `*_PACKET_LOSS`, `*_NACK_*`, `PRB_*_UTILIZATION` (a
  congestion signal), `UE_DL_LATENCY_MS`, `RTWP_AVG`, `ES/SES/UAS`.
- **Egyptian geography**: regions are `CAI, DEL, ALX, UPP, SIN, HUB`; `QISM` is a district within
  a region. See [[Network Overview]] for how the demo network maps to these.
- The crawled schema docs (§1) are the place to look up an exact **column type, DDL, or lineage**;
  the KPI CSVs (§2–3) are the place to compute **numbers**.
