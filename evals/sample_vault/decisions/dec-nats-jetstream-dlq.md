---
id: dec-nats-jetstream-dlq
type: decision
title: NATS JetStream with Bounded Exponential Backoff and DLQ
status: active
tags: [messaging, queue, nats, dlq]
aliases: [nats-jetstream-dlq, bounded-retry-policy]
updated_at: 2026-10-28T13:05:00Z
---
# NATS JetStream with Bounded Exponential Backoff and DLQ

## Decision
Helios asynchronous workers MUST use NATS JetStream as the message queue broker with bounded exponential backoff (`DLQ_MAX_DELIVER=5`) and automatic routing of `ERR_POISON_MSG` payloads to a dedicated dead-letter stream.

## Context
Adopted after the [[log-v241-outage-postmortem]] incident exposed unbounded immediate retry storms in [[dec-rabbitmq-unbounded-retry]].

## Related
- [[proj-event-ingest]]
- [[log-v241-outage-postmortem]]
- [[dec-rabbitmq-unbounded-retry]]
