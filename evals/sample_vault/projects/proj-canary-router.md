---
id: proj-canary-router
type: project
title: Helios Canary Traffic Router
status: active
tags: [canary, deployment, traffic, rollout]
aliases: [canary-router, traffic-splitter, safely shifting live users onto a new release]
updated_at: 2026-11-27T08:50:00Z
---
# Helios Canary Traffic Router

## Overview
`proj-canary-router` orchestrates weighted L7 traffic splitting between baseline and canary deployments using feature weights synced via [[dec-edge-kv-flag-eval]].

## Rollout Guardrails
- `CANARY_STEP_PCT=10`: increments production cohort exposure by 10% every 10 minutes after health checks pass.
- `ROLLBACK_ERROR_RATIO=0.02`: halts promotion and reverts weights to 0% if HTTP 5xx ratio crosses 2%.

## Related
- [[dec-edge-kv-flag-eval]]
- [[log-cold-start-profiling]]
