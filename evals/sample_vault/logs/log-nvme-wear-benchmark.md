---
id: log-nvme-wear-benchmark
type: log
title: "Benchmark Log: NVMe Queue Depth Under WAL_SYNC_MODE"
status: active
tags: [benchmark, nvme, wal, storage]
aliases: [nvme-wal-benchmark, storage-iops-test, how fast SSDs write under heavy load]
updated_at: 2026-10-01T16:30:00Z
---
# Benchmark Log: NVMe Queue Depth Under WAL_SYNC_MODE

## Summary
Executed synthetic `fio` 4 KiB random write benchmarks (`NVME_QD=64`) comparing per-write `fsync` against `WAL_SYNC_MODE=group_commit_5ms` for [[dec-wal-fsync-batched]].

## Measurements
- `WAL_SYNC_MODE=always`: `FIO_IOPS_4K=13400`, p99 append latency `19.4 ms`.
- `WAL_SYNC_MODE=group_commit_5ms`: `FIO_IOPS_4K=82000`, p99 append latency `5.8 ms`.

## Related
- [[dec-wal-fsync-batched]]
- [[proj-event-ingest]]
