---
id: proj-observability-mesh
type: project
title: Helios Observability Mesh and Alerting
status: active
tags: [observability, alerting, slo, opentelemetry]
aliases: [observability-mesh, metrics-and-alerts, engineer paging for request latency spikes]
updated_at: 2026-11-26T16:20:00Z
---
# Helios Observability Mesh and Alerting

## Overview
`proj-observability-mesh` aggregates Prometheus histograms, OpenTelemetry spans from [[dec-otel-tail-sampling]], and multi-window burn-rate monitors to notify on-call responders.

## Alerting Policy
- `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector.monitoring:4317`
- `SLO_BURN_RATE_ALERT=14.4`: triggers high-urgency PagerDuty escalation when `p99_budget_ms` error budget burn exceeds 2% within 1 hour.

## Related
- [[dec-otel-tail-sampling]]
- [[log-slo-burn-incident]]
