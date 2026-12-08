---
id: proj-billing-ledger
type: project
title: Helios Billing Ledger Service
status: active
tags: [billing, postgres, ledger, service]
aliases: [billing-ledger, double-entry-accounting]
updated_at: 2026-11-20T10:00:00Z
---
# Helios Billing Ledger Service

## Overview
`proj-billing-ledger` records immutable double-entry financial transactions for Helios Platform tenants. Runs release `v2.4.1` backed by PostgreSQL through [[dec-pgbouncer-tx-pool]].

## Key Invariants & Error Codes
- `ERR_DOUBLE_ENTRY_MISMATCH`: raised whenever sum of debit and credit postings in a journal batch is non-zero; halts commit and triggers reconciliation alert.
- `LEDGER_IDEMPOTENCY_TTL_HR=72`: deduplicates invoice retries per [[pref-idempotent-mutations]].

## Related
- [[dec-pgbouncer-tx-pool]]
- [[pref-idempotent-mutations]]
- [[log-pgbouncer-rollout-notes]]
