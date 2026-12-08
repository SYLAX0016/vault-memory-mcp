---
id: dec-token-bucket-local
type: decision
title: In-Memory Token Bucket Rate Limiter
status: archived
tags: [rate-limit, gateway, api, token-bucket]
aliases: [local-rate-limiter, gateway-token-bucket]
updated_at: 2026-03-18T11:00:00Z
archived_at: 2026-09-20T16:00:00Z
archive_reason: Superseded by [[dec-redis-sliding-window]] because per-instance memory token buckets drifted under autoscaling.
---
# In-Memory Token Bucket Rate Limiter

## Legacy Decision
The API gateway rate limiting algorithm enforces a local in-memory token bucket policy per edge instance, returning `ERR_RATE_LIMIT` when local tokens deplete.

## Why Archived
The local token bucket policy allowed tenants to multiply effective burst quotas across autoscaled API gateway nodes. Replaced by [[dec-redis-sliding-window]].
