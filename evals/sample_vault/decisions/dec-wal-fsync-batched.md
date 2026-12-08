---
id: dec-wal-fsync-batched
type: decision
title: Group-Commit Batched WAL Sync Mode
status: active
tags: [storage, wal, durability, performance]
aliases: [batched-wal-sync, group-commit-fsync]
updated_at: 2026-10-02T12:15:00Z
---
# Group-Commit Batched WAL Sync Mode

## Decision
The Helios event store MUST run with `WAL_SYNC_MODE=group_commit_5ms`, flushing the write-ahead log in 5 ms group-commit intervals instead of issuing `fsync` on every individual write.

## Context
Strict per-write durability in [[dec-wal-sync-every-write]] saturated NVMe queues and pushed write tail latency beyond `p99_budget_ms`. Group commit preserves crash durability within a 5 ms RPO window while increasing throughput 6x.

## Operational Guardrails
- `WAL_SYNC_MODE=group_commit_5ms`
- `WAL_SEGMENT_MAX_MB=256`
- Validated against NVMe wear tests in [[log-nvme-wear-benchmark]].

## Related
- [[proj-event-ingest]]
- [[dec-wal-sync-every-write]]
