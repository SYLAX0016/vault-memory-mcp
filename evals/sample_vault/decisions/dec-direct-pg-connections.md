---
id: dec-direct-pg-connections
type: decision
title: Direct PostgreSQL Connections Per Microservice Pod
status: archived
tags: [postgres, database, connections, pooling]
aliases: [direct-postgres-connections, per-pod-db-pool]
updated_at: 2026-04-10T09:00:00Z
archived_at: 2026-10-15T14:30:00Z
archive_reason: Superseded by [[dec-pgbouncer-tx-pool]] after connection exhaustion incidents at 1200 microservice pods.
---
# Direct PostgreSQL Connections Per Microservice Pod

## Legacy Decision
Each Helios microservice pod maintains a direct local PostgreSQL connection pooling strategy (`MAX_DB_CONNS_PER_POD=20`) directly against the primary database socket without an external proxy.

## Why Archived
PostgreSQL connection pooling per microservice pod failed during horizontal autoscaling when 1,200 pods exceeded `max_connections=4000`. Replaced by [[dec-pgbouncer-tx-pool]].
