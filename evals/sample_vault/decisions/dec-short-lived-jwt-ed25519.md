---
id: dec-short-lived-jwt-ed25519
type: decision
title: Short-Lived Ed25519 Asymmetric JWT Access Tokens
status: active
tags: [auth, jwt, security, ed25519]
aliases: [ed25519-jwt, asymmetric-jwks-auth]
updated_at: 2026-08-14T17:45:00Z
---
# Short-Lived Ed25519 Asymmetric JWT Access Tokens

## Decision
Helios authentication MUST sign access tokens using Ed25519 (`EdDSA`) with a strict 15-minute TTL (`JWT_TTL_SECONDS=900`), verifying signatures via rotated JWKS endpoints.

## Context
This replaces [[dec-long-lived-hs256-jwt]], eliminating shared symmetric HMAC secrets across downstream services and shrinking the blast radius of leaked bearer tokens.

## Policy
- Signing algorithm: `EdDSA` (Ed25519)
- Access token TTL policy: `JWT_TTL_SECONDS=900`
- Refresh rotation handled exclusively by [[proj-identity-core]].

## Related
- [[proj-identity-core]]
- [[dec-long-lived-hs256-jwt]]
