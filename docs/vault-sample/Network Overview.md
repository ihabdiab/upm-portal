---
title: Network Overview
tags:
  - network
  - reference
aliases:
  - Network
  - RAN Overview
---

# Network Overview

The SON-managed radio network is organized into four regions — [[North]], [[South]], East, and West — each carrying a mix of CS (circuit-switched) and PS (packet-switched) cells. Daily and hourly KPIs land in the platform tables `hybrid_cs_cell`, `hybrid_ps_cell`, and `kpi_daily`.

> [!info] How to read this vault
> Region notes describe local characteristics and known issues. Runbooks (see [[Escalation Runbook]] and [[Maintenance Log]]) describe process. The platform also writes its own daily briefings and incident notes into `UPM Journal/` — those link back here automatically.

## Key metrics

- **Traffic** — CS traffic in Erlangs (`traffic_erl`), daily volume in GB (`traffic_gb`).
- **Drop rate** — call/session drop percentage (`drop_rate`). See [[Glossary]].
- **Availability** — daily cell availability percentage (`availability_pct`).

## Regions at a glance

- [[North]] — highest traffic, priority region.
- [[South]] — steady load, occasional availability dips.
- East / West — mid-tier load.
