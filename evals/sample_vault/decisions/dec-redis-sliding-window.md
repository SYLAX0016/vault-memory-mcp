---
id: dec-redis-sliding-window
type: decision
title: Distributed Redis Sliding Window Rate Limiter
status: active
tags: [rate-limit, gateway, redis, api]
aliases: [redis-rate-limiter, sliding-window-limiter]
updated_at: 2026-09-20T16:00:00Z
---
# Distributed Redis Sliding Window Rate Limiter

## Decision
The Helios API gateway MUST enforce tenant and IP quotas using a centralized Redis sliding-window Lua script rather than local in-memory token buckets. Rejected requests return HTTP 429 with error code `ERR_RATE_LIMIT`.

## Context
Replacing [[dec-token-bucket-local]] fixed quota drift when edge pods autoscaled between 12 and 80 replicas. A shared Redis cluster tracks exact sliding-window counters per tenant tier.

## Parameters
- `RATE_LIMIT_WINDOW_MS=60000`
- `RATE_LIMIT_FAIL_MODE=open_with_local_fallback`
- Emits `X-RateLimit-Remaining` and triggers `ERR_RATE_LIMIT` on breach.

## Related
- [[proj-edge-gateway]]
- [[dec-token-bucket-local]]
