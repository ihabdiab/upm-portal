---
title: South
tags:
  - region
aliases:
  - South Region
---

# South

South carries a steady, mid-level load. Its defining risk is **availability**: a handful of sites sit on older power infrastructure and can dip below the 99% availability target after grid events.

> [!tip] Investigating South availability
> If `availability_pct` drops for South in `kpi_daily`, look for a `low` outlier and correlate with the grid-event notes in the [[Maintenance Log]]. Sustained dips are an [[Escalation Runbook]] trigger.

## Related

- [[Network Overview]]
- [[North]]
