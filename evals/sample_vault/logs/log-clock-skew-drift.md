---
id: log-clock-skew-drift
type: log
title: "Audit Log: NTP Stratum-1 Drift on Bare-Metal Brokers"
status: active
tags: [ntp, clock, chrony, brokers]
aliases: [ntp-drift-audit, chrony-skew-log]
updated_at: 2026-11-29T10:15:00Z
---
# Audit Log: NTP Stratum-1 Drift on Bare-Metal Brokers

## Summary
Detected 140 ms UTC epoch divergence between bare-metal NATS brokers in Rack B4 and Rack C2 feeding [[proj-event-ingest]], triggering `ERR_MONOTONIC_GAP` warnings in ledger ordering logs.

## Findings
- Quartz oscillator drift reached `CHRONY_SLEW_PPM=120` after an upstream Stratum-1 GPS appliance dropped packets.
- Switched `chrony` daemon to dual-redundant PTP hardware clocks per rack to keep inter-broker skew under 2 ms.

## Related
- [[proj-event-ingest]]
