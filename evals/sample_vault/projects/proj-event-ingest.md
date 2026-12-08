---
id: proj-event-ingest
type: project
title: High-Throughput Event Ingestion Pipeline
status: active
tags: [ingest, streaming, wal, nats]
aliases: [event-ingest-pipeline, telemetry-intake]
updated_at: 2026-11-25T09:30:00Z
---
# High-Throughput Event Ingestion Pipeline

## Overview
`proj-event-ingest` buffers tenant analytics events onto local NVMe WAL segments using [[dec-wal-fsync-batched]] before publishing normalized envelopes to [[dec-nats-jetstream-dlq]].

## Runtime Parameters
- `INGEST_BATCH_MAX_BYTES=4194304`: caps incoming gRPC batch frame payload at 4 MiB.
- `WAL_SYNC_MODE=group_commit_5ms`
- Release candidate `v2.5.0-rc1` added per-partition consumer lag gauges.

## Related
- [[dec-wal-fsync-batched]]
- [[dec-nats-jetstream-dlq]]
- [[log-clock-skew-drift]]
