---
id: pref-protobuf-compat
type: preference
title: Backward-Compatible Protobuf Field Evolution Rules
status: active
tags: [protobuf, grpc, schema, compatibility]
aliases: [protobuf-compat, schema-evolution]
updated_at: 2026-11-14T10:30:00Z
---
# Backward-Compatible Protobuf Field Evolution Rules

## Preference
Every `.proto` contract governed by [[dec-grpc-protobuf-v3]] MUST pass `BUF_BREAKING_STRICT` CI checks and declare `PROTO_RESERVED_TAGS` whenever removing or renaming fields.

## Rules
- Never reuse field numbers or wire names across releases.
- Enumerations must include a zero-valued `*_UNSPECIFIED` sentinel.
- Wire types for existing fields may never change in place.

## Related
- [[dec-grpc-protobuf-v3]]
