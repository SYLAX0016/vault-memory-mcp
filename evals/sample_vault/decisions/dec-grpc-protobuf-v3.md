---
id: dec-grpc-protobuf-v3
type: decision
title: Internal gRPC with Protobuf v3 and Strict Buf Lint
status: active
tags: [rpc, grpc, protobuf, serialization]
aliases: [grpc-protobuf-rpc, internal-grpc-transport]
updated_at: 2026-09-05T11:10:00Z
---
# Internal gRPC with Protobuf v3 and Strict Buf Lint

## Decision
Internal service-to-service RPC transport across Helios MUST use HTTP/2 gRPC with Protobuf v3 payload serialization, enforced by `buf breaking` in CI.

## Context
Migrating off [[dec-internal-rest-json]] cut inter-service serialization CPU by 38% and removed manual JSON schema drift between producers and consumers.

## Standards
- `GRPC_MAX_RECV_MB=16`
- Mandatory deadline propagation matching `p99_budget_ms`
- Compatibility rules defined in [[pref-protobuf-compat]].

## Related
- [[pref-protobuf-compat]]
- [[dec-internal-rest-json]]
