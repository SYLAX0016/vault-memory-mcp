---
id: dec-pgbouncer-tx-pool
type: decision
title: Use PgBouncer Transaction Pooling for Helios Services
status: active
tags: [postgres, database, pgbouncer, pooling]
aliases: [pgbouncer-tx-pool, transaction-pooling]
updated_at: 2026-10-15T14:30:00Z
---
# Use PgBouncer Transaction Pooling for Helios Services

## Decision
All Helios microservices connecting to primary PostgreSQL clusters MUST route traffic through `pgbouncer-tx-pool` in `transaction` pool mode instead of opening direct per-pod connections.

## Context
During the v2.3.x traffic surge, scaling to 1,200 Kubernetes pods saturated PostgreSQL `max_connections` under the legacy pattern documented in [[dec-direct-pg-connections]]. Idle connection overhead degraded query scheduling and threatened `p99_budget_ms` targets.

## Configuration
- `POOL_MODE=transaction`
- `SERVER_LIFETIME_SEC=1800`
- `DEFAULT_POOL_SIZE=40`
- Disable session-level prepared statements (`PREPARED_STMT_MODE=off`) unless explicitly isolated.

## Related
- [[proj-billing-ledger]]
- [[log-pgbouncer-rollout-notes]]
- [[dec-direct-pg-connections]]
