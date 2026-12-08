---
id: log-cold-start-profiling
type: log
title: "Profiling Log: JVM Heap Warmup and JIT Compilation Delay"
status: active
tags: [profiling, jvm, jit, warmup]
aliases: [jvm-warmup-profile, jit-startup-trace]
updated_at: 2026-11-24T13:00:00Z
---
# Profiling Log: JVM Heap Warmup and JIT Compilation Delay

## Summary
Captured flamegraphs on newly booted Java 21 containers (`ZGC_HEAP_MB=2048`) handling initial traffic cohorts in [[proj-canary-router]].

## Observations
- Tier-1 bytecode classloading and C2 JIT compilation consumed 65% of CPU for `JIT_WARMUP_SEC=18` after container boot, elevating tail response latency 4x until hot paths compiled.
- Adding a synthetic 20-second AppCDS pre-warm probe eliminated startup tail spikes.

## Related
- [[proj-canary-router]]
