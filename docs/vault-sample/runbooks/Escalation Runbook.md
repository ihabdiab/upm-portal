---
title: Escalation Runbook
tags:
  - runbook
  - process
aliases:
  - Escalation
  - Escalation Policy
---

# Escalation Runbook

The standard path for turning a detected anomaly into an owned, resolved incident.

> [!abstract] Severity from z-score
> The platform's anomaly engine reports a robust z-score. Map it to severity:
> - **|z| ≥ 5** → Sev-1 (page on-call immediately)
> - **3.5 ≤ |z| < 5** → Sev-2 (ticket + acknowledge within SLA)
> - **|z| < 3.5** → informational (log, no page)

## Steps

1. **Confirm** the anomaly in the assistant: profile the table and run the numbers.
2. **Classify** severity using the z-score band above.
3. **Check context** — read the region note (e.g. [[North]], [[South]]) and the [[Maintenance Log]] for a known cause.
4. **Own it** — assign a responder. [[North]] uses a tightened 15-minute ack SLA.
5. **Record** — the incident note the platform wrote in `UPM Journal/Incidents/` is the source of truth; update its `status` when resolved.

> [!danger] Do not
> Do not close a Sev-1 on a single clean reading — confirm the metric has recovered across at least two loads.

## Related

- [[Network Overview]]
- [[Maintenance Log]]
