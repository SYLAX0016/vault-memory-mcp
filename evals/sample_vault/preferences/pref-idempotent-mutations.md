---
id: pref-idempotent-mutations
type: preference
title: Require Idempotency Keys on State-Changing Endpoints
status: active
tags: [api, reliability, mutations, billing]
aliases: [idempotent-writes, avoiding duplicate side effects on client retry]
updated_at: 2026-11-15T12:00:00Z
---
# Require Idempotency Keys on State-Changing Endpoints

## Preference
All mutating HTTP and gRPC endpoints in Helios Platform MUST require an `Idempotency-Key` header and persist request fingerprints for at least 24 hours (`72` hours for [[proj-billing-ledger]]).

## Error Semantics
- `ERR_IDEMPOTENCY_CONFLICT`: returned with HTTP 409 when a caller reuses an `Idempotency-Key` with a different canonical payload hash.
- Identical payload replays return the cached response verbatim without re-executing mutations.

## Related
- [[proj-billing-ledger]]
- [[dec-pgbouncer-tx-pool]]
