---
id: dec-internal-rest-json
type: decision
title: Internal REST JSON Over HTTP/1.1 Between Services
status: archived
tags: [rpc, api, http, serialization]
aliases: [internal-rest-json, http1-service-calls]
updated_at: 2026-02-01T13:20:00Z
archived_at: 2026-09-05T11:10:00Z
archive_reason: Superseded by [[dec-grpc-protobuf-v3]] due to JSON payload serialization overhead and lack of strict schema evolution.
---
# Internal REST JSON Over HTTP/1.1 Between Services

## Legacy Decision
The internal service-to-service RPC transport and payload serialization standard uses REST endpoints over HTTP/1.1 with UTF-8 JSON bodies.

## Why Archived
Internal service-to-service RPC transport over HTTP/1.1 JSON lacked connection multiplexing and produced frequent breaking payload serialization regressions. Replaced by [[dec-grpc-protobuf-v3]].
