---
id: dec-statsd-100pct-traces
type: decision
title: Unfiltered 100% Trace Export via Legacy StatsD Collector
status: archived
tags: [observability, tracing, telemetry, sampling]
aliases: [statsd-full-traces, unsampled-tracing]
updated_at: 2026-03-04T09:30:00Z
archived_at: 2026-11-01T08:00:00Z
archive_reason: Superseded by [[dec-otel-tail-sampling]] after full-trace telemetry export exceeded observability spend budget.
---
# Unfiltered 100% Trace Export via Legacy StatsD Collector

## Legacy Decision
The distributed tracing sampling and telemetry export pipeline forwards 100% of all span payloads un-sampled through the legacy StatsD UDP collector.

## Why Archived
Unfiltered distributed tracing sampling flooded the telemetry export pipeline with redundant health-check spans and exceeded storage quotas. Replaced by [[dec-otel-tail-sampling]].
