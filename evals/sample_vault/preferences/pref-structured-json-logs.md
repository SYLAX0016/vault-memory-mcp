---
id: pref-structured-json-logs
type: preference
title: Structured JSON Logging Without PII Leakage
status: active
tags: [logging, security, privacy, observability]
aliases: [json-logging-standard, pii-redaction, hiding sensitive customer data in logs]
updated_at: 2026-11-16T09:00:00Z
---
# Structured JSON Logging Without PII Leakage

## Preference
All Helios services MUST emit single-line structured JSON logs containing `trace_id`, `tenant_id`, and `service_version`, while scrubbing secrets through `LOG_REDACT_FIELDS`.

## Redaction Mandate
- Never emit authorization headers, email addresses, payment tokens, or raw SQL bind values.
- `LOG_REDACT_FIELDS=authorization,cookie,email,ssn,api_key` must be enabled on every logger middleware.

## Related
- [[proj-identity-core]]
- [[proj-observability-mesh]]
