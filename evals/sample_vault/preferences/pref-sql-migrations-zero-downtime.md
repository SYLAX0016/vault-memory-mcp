---
id: pref-sql-migrations-zero-downtime
type: preference
title: Expand-and-Contract Zero-Downtime SQL Migrations
status: active
tags: [postgres, migrations, database, deployment]
aliases: [zero-downtime-migrations, expand-contract-sql, changing database columns without taking the site offline]
updated_at: 2026-11-17T15:40:00Z
---
# Expand-and-Contract Zero-Downtime SQL Migrations

## Preference
Schema changes against production PostgreSQL clusters MUST follow the expand-and-contract pattern with strict lock guardrails (`LOCK_TIMEOUT_MS=500`, `STATEMENT_TIMEOUT_MS=3000`).

## Workflow
1. Expand: add nullable fields or shadow tables without `ACCESS EXCLUSIVE` long locks.
2. Backfill in bounded batches while dual-writing application code is deployed.
3. Contract: drop legacy schema elements only after two full release cycles.

## Related
- [[dec-pgbouncer-tx-pool]]
- [[proj-billing-ledger]]
