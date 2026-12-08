---
id: dec-edge-kv-flag-eval
type: decision
title: Dynamic Edge KV Feature Flag Evaluation with Kill Switches
status: active
tags: [feature-flags, config, kv, rollout]
aliases: [edge-kv-flags, dynamic-kill-switch]
updated_at: 2026-09-30T18:00:00Z
---
# Dynamic Edge KV Feature Flag Evaluation with Kill Switches

## Decision
Runtime feature flag evaluation and progressive rollout toggles MUST read from distributed Edge KV stores (`FLAG_SYNC_POLL_MS=2000`), enabling instant kill switches without pod restarts.

## Context
Supersedes [[dec-static-env-flags]], which required full Kubernetes rolling deployments to toggle canary percentages in [[proj-canary-router]].

## Related
- [[proj-canary-router]]
- [[proj-edge-gateway]]
- [[dec-static-env-flags]]
