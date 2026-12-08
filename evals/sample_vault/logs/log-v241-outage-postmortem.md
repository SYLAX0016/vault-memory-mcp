---
id: log-v241-outage-postmortem
type: log
title: "Postmortem: v2.4.1 Queue Retry Storm in EU-West"
status: active
tags: [postmortem, outage, messaging, eu-west]
aliases: [v241-postmortem, eu-west-retry-storm]
updated_at: 2026-10-29T18:00:00Z
---
# Postmortem: v2.4.1 Queue Retry Storm in EU-West

## Summary
On 2026-10-27 (`incident-2026-10`), release `v2.4.1` in `EU_WEST_1` ingested 1,400 malformed billing webhook payloads triggering `ERR_POISON_MSG`. Under legacy immediate-requeue semantics, consumer pods entered a tight retry loop for 22 minutes.

## Remediation
- Purged poisoned batch and promoted [[dec-nats-jetstream-dlq]] with `DLQ_MAX_DELIVER=5`.
- Added schema pre-validation in [[proj-event-ingest]] prior to enqueue.

## Related
- [[dec-nats-jetstream-dlq]]
- [[proj-event-ingest]]
