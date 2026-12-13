# Ephemeral session API

Base path: /v1. Use HTTPS in production.

- POST /sessions: create public or private session. Body fields: ttl_seconds (60–86400) and visibility (public or private). Returns opaque session ID, one-time owner token, expiry and, for public sessions, a read-only viewer event URL.
- GET /sessions/{id}: owner or public-view token; returns session metadata.
- GET /sessions/{id}/events: Server-Sent Events. Public view token is read-only; private session requires owner bearer token.
- POST /sessions/{id}/events: owner bearer only; publishes an event to current subscribers.
- DELETE /sessions/{id}: owner bearer only; revokes the session.

Never put the owner token in a URL. The prototype places a public viewer token in the viewer URL for convenient sharing; use HTTPS only. The API does not proxy SDR IQ, expose RF transmit controls, or create an RF cryptographic key.
