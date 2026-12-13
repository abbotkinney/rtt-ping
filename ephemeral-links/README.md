# Ephemeral session service

Run locally from the repository root:

    python -m pip install -r ephemeral-links/requirements.txt
    PYTHONPATH=ephemeral-links uvicorn session_gateway.app:app --host 127.0.0.1 --port 8787

Create a session with POST /v1/sessions and JSON {"visibility":"public","ttl_seconds":900}. The response includes a one-time owner bearer token. Public sessions also return a read-only viewer event URL. Private sessions have no viewer token or public URL.

The owner token is required to publish events and revoke a session. Public viewer tokens can only read the event stream. Raw tokens are not stored; only SHA-256 digests are persisted. TTL is limited to 60 seconds through 24 hours.

The example binds to loopback. Before internet exposure, deploy behind TLS and add rate limiting, origin policy, durable event transport, audit logs, monitoring and managed secrets. Event delivery is currently in-memory and is lost on process restart. The service shares event metadata only; it does not proxy SDR IQ or remote RF controls.
