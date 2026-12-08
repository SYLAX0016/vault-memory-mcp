---
id: pref-graceful-shutdown-drain
type: preference
title: SIGTERM Connection Drain Before Pod Termination
status: active
tags: [kubernetes, lifecycle, shutdown, availability]
aliases: [sigterm-drain, pod-termination-grace]
updated_at: 2026-11-23T17:10:00Z
---
# SIGTERM Connection Drain Before Pod Termination

## Preference
Every stateless pod in Helios Platform MUST handle `SIGTERM` via a Kubernetes `preStop` sleep (`5s`) followed by an active socket drain window (`DRAIN_GRACE_SEC=25`) before container exit.

## Behavior
- Mark `/readyz` unhealthy immediately on signal receipt so load balancers stop dispatching new traffic.
- Allow all inflight work to complete cleanly; emit `ERR_INFLIGHT_ABORT` only if the grace deadline expires prior to socket closure.

## Related
- [[proj-edge-gateway]]
- [[proj-canary-router]]
