---
id: dec-wal-sync-every-write
type: decision
title: Synchronous WAL Flush on Every Write
status: archived
tags: [storage, wal, durability, disk]
aliases: [wal-every-write, strict-fsync-mode]
updated_at: 2026-02-12T08:00:00Z
archived_at: 2026-10-02T12:15:00Z
archive_reason: Superseded by [[dec-wal-fsync-batched]] after NVMe queue saturation raised write latency above p99_budget_ms.
---
# Synchronous WAL Flush on Every Write

## Legacy Decision
Configure `WAL_SYNC_MODE=always` so the write-ahead log durability flush interval triggers a synchronous `fsync()` syscall on every append operation.

## Why Archived
Running `WAL_SYNC_MODE=always` on every write caused severe NVMe write amplification and breached `p99_budget_ms` during ingestion spikes. Replaced by [[dec-wal-fsync-batched]].
