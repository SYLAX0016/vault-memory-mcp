---
id: log-pgbouncer-rollout-notes
type: log
title: "Rollout Log: Migrating Billing Cluster to pgbouncer-tx-pool"
status: active
tags: [postgres, pgbouncer, rollout, billing]
aliases: [pgbouncer-rollout-log, billing-pool-migration]
updated_at: 2026-10-18T14:00:00Z
---
# Rollout Log: Migrating Billing Cluster to pgbouncer-tx-pool

## Summary
Cut over [[proj-billing-ledger]] production database traffic to `pgbouncer-tx-pool` under [[dec-pgbouncer-tx-pool]]. Active backend PostgreSQL connections dropped from 1,140 to 64 while staying well within `p99_budget_ms=45`.

## Key Finding
Initial canary failed until `PREPARED_STMT_MODE=off` was set in the SQLAlchemy asyncpg driver; transaction-mode pooling cannot pin named prepared statements across pooled sessions.

## Related
- [[dec-pgbouncer-tx-pool]]
- [[proj-billing-ledger]]
