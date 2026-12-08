---
id: dec-rabbitmq-unbounded-retry
type: decision
title: RabbitMQ Classic Queues with Unbounded Immediate Retry
status: archived
tags: [messaging, queue, retry, dlq]
aliases: [rabbitmq-unbounded-retry, classic-queue-broker]
updated_at: 2026-03-28T16:10:00Z
archived_at: 2026-10-28T13:05:00Z
archive_reason: Superseded by [[dec-nats-jetstream-dlq]] after poison messages caused a retry storm in v2.3.0.
---
# RabbitMQ Classic Queues with Unbounded Immediate Retry

## Legacy Decision
The message queue broker and dead-letter retry backpressure design requeues failed deliveries immediately on RabbitMQ classic queues with no retry cap or dead-letter routing.

## Why Archived
Missing dead-letter retry backpressure allowed malformed `ERR_POISON_MSG` events to starve healthy worker threads indefinitely. Replaced by [[dec-nats-jetstream-dlq]].
