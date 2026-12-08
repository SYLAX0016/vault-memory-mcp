---
id: proj-edge-gateway
type: project
title: Helios Edge API Gateway
status: active
tags: [gateway, tls, security, routing]
aliases: [edge-api-gateway, ingress-proxy]
updated_at: 2026-11-22T14:15:00Z
---
# Helios Edge API Gateway

## Overview
`proj-edge-gateway` terminates external client TLS connections, injects correlation headers, enforces tenant rate limits via [[dec-redis-sliding-window]], and evaluates rollout flags from [[dec-edge-kv-flag-eval]].

## Runtime Configuration
- `TLS_MIN_VERSION=1.3`: rejects legacy TLS 1.1/1.2 handshakes at edge listeners.
- `X-Helios-Trace-Id`: injected on every ingress request and propagated downstream.
- `p99_budget_ms=45`: gateway proxy overhead ceiling before upstream dispatch.
- Enforces `ERR_RATE_LIMIT` responses when Redis sliding window exceeds tier quota.

## Related
- [[dec-redis-sliding-window]]
- [[dec-edge-kv-flag-eval]]
- [[log-slo-burn-incident]]
