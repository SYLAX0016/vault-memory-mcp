---
id: dec-otel-tail-sampling
type: decision
title: OpenTelemetry Collector with Tail-Based Error Sampling
status: active
tags: [observability, tracing, opentelemetry, sampling]
aliases: [otel-tail-sampling, adaptive-trace-sampling]
updated_at: 2026-11-01T08:00:00Z
---
# OpenTelemetry Collector with Tail-Based Error Sampling

## Decision
The Helios distributed tracing and telemetry export pipeline MUST use an OpenTelemetry Collector tier configured with tail-based sampling: 100% retention for error (`5xx`) and `p99_budget_ms` breach traces, and 5% baseline sampling (`OTEL_TAIL_SAMPLE_PCT=5`) for healthy spans.

## Context
Exporting 100% of traces via the legacy StatsD pipeline ([[dec-statsd-100pct-traces]]) tripled storage costs without improving incident triage.

## Related
- [[proj-observability-mesh]]
- [[log-slo-burn-incident]]
- [[dec-statsd-100pct-traces]]
