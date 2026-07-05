---
title: Glossary
tags:
  - reference
aliases:
  - Definitions
  - KPI Glossary
---

# Glossary

Definitions for the KPIs the platform tracks. Referenced from [[Network Overview]].

> [!example] Terms
> - **CS** — circuit-switched (voice) domain; table `hybrid_cs_cell`.
> - **PS** — packet-switched (data) domain; table `hybrid_ps_cell`.
> - **traffic_erl** — carried CS traffic in Erlangs (one Erlang = one channel busy for the full period).
> - **traffic_gb** — daily PS data volume in gigabytes; see `kpi_daily`.
> - **drop_rate** — percentage of calls/sessions that dropped abnormally. Lower is better.
> - **availability_pct** — percentage of the period a cell was in service. Target ≥ 99%.
> - **z-score** — robust outlier score used by the anomaly engine; see [[Escalation Runbook]] for severity bands.

## Related

- [[Network Overview]]
- [[Escalation Runbook]]
