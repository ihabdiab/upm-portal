---
title: North
tags:
  - region
  - priority
aliases:
  - North Region
---

# North

North is the highest-traffic region in the network and is treated as **priority** for incident response. It anchors the busiest CS and PS cells and typically leads the fleet on `traffic_gb`.

> [!warning] Watch item
> North occasionally shows high-side traffic outliers during evening peak. When the platform flags a `high` anomaly on North, cross-check against the [[Maintenance Log]] before escalating — a spike often coincides with a neighboring cell in maintenance.

## Escalation

North incidents follow the standard path in [[Escalation Runbook]], but with a tightened SLA: acknowledge within 15 minutes during business hours.

## Related

- [[Network Overview]]
- [[South]]
