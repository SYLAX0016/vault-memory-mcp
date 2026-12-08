---
id: dec-static-env-flags
type: decision
title: Static Process Environment Variables for Feature Flags
status: archived
tags: [feature-flags, config, rollout, deployment]
aliases: [env-feature-flags, static-rollout-toggles]
updated_at: 2026-01-12T07:45:00Z
archived_at: 2026-09-30T18:00:00Z
archive_reason: Superseded by [[dec-edge-kv-flag-eval]] because changing runtime feature flags required full Kubernetes rolling restarts.
---
# Static Process Environment Variables for Feature Flags

## Legacy Decision
Runtime feature flag evaluation and progressive rollout toggles are injected via static ConfigMap environment variables read once at process startup.

## Why Archived
Static environment toggles prevented rapid rollback during progressive rollout regressions because updating flags took 12 minutes of pod restarts. Replaced by [[dec-edge-kv-flag-eval]].
