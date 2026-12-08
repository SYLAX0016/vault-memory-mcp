---
id: dec-long-lived-hs256-jwt
type: decision
title: Long-Lived HS256 Symmetric JWT Access Tokens
status: archived
tags: [auth, jwt, security, tokens]
aliases: [hs256-jwt-tokens, symmetric-access-token]
updated_at: 2026-01-25T10:00:00Z
archived_at: 2026-08-14T17:45:00Z
archive_reason: Superseded by [[dec-short-lived-jwt-ed25519]] to adopt asymmetric JWKS verification and 15-minute token TTL policy.
---
# Long-Lived HS256 Symmetric JWT Access Tokens

## Legacy Decision
The JWT signing algorithm and access token TTL policy uses shared-secret `HS256` HMAC signatures with a 24-hour expiration (`JWT_TTL_SECONDS=86400`).

## Why Archived
Sharing a symmetric JWT signing secret across all backend pods created an unacceptable lateral movement risk, and 24-hour access token TTL delayed revocation. Replaced by [[dec-short-lived-jwt-ed25519]].
