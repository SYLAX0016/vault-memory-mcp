---
id: log-slo-burn-incident
type: log
title: "Incident Log: Gateway p99_budget_ms Breach on 2026-11-12"
status: active
tags: [incident, slo, gateway, latency]
aliases: [slo-burn-20261112, gateway-latency-incident]
updated_at: 2026-11-13T09:45:00Z
---
# Incident Log: Gateway p99_budget_ms Breach on 2026-11-12

## Summary
At 14:12 UTC, [[proj-edge-gateway]] breached `p99_budget_ms` for 11 minutes, firing `SLO_BURN_RATE_ALERT` in [[proj-observability-mesh]]. Clients observed `ERR_UPSTREAM_TIMEOUT` (HTTP 504).

## Root Cause
Kernel `net.core.somaxconn` on two ingress nodes was left at 128 instead of 4096, causing `SYN_BACKLOG_DROP` increments during a burst of TLS 1.3 handshakes.

## Related
- [[proj-edge-gateway]]
- [[proj-observability-mesh]]
- [[dec-otel-tail-sampling]]
