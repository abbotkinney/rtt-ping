# Remote SDR Registry (RTT-Ping)

This service is the first multi-SDR control-plane component. It catalogs digital
SDR servers reachable over the public internet, LAN, or a private overlay such
as WireGuard. The registry stores endpoint identity, URL, transport label,
health and advertised capabilities.

## Run locally

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r remote-sdr/requirements.txt
export RTTPING_REGISTRY_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uvicorn registry:app --app-dir remote-sdr --host 127.0.0.1 --port 8788
```

Put the service behind a TLS reverse proxy before exposing it beyond localhost.
Keep the bearer token in a secret manager or environment variable; never put it
in a URL, QR code, or client-side source.

## Register a remote SDR

```bash
curl -X POST https://registry.example.net/v1/endpoints \
  -H "Authorization: Bearer $RTTPING_REGISTRY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name":"Roof SDR",
    "base_url":"https://10.8.0.4:9443",
    "transport":"wireguard",
    "site_id":"roof-site",
    "capabilities":{
      "rx":true,"tx":false,"iq_stream":true,
      "chirp_ping":false,"frequencies_hz":[903900000],
      "sample_rates_hz":[250000,1000000],
      "bandwidths_hz":[125000],"tx_authorized":false
    }
  }'
```

The endpoint URL above is reachable only if the client has a route to that
WireGuard address and the SDR server itself presents a trusted TLS certificate.
WireGuard supplies private IP reachability; it does not provide SDR discovery,
application authentication, IQ transport, or RF protocol semantics.

## API

- `GET /healthz` — service health.
- `GET /v1/endpoints` — authenticated endpoint catalog (no secrets).
- `GET /v1/endpoints/{id}` — one endpoint.
- `POST /v1/endpoints` — register endpoint (registry bearer token).
- `PUT /v1/endpoints/{id}/heartbeat` — update health (registry bearer token).
- `DELETE /v1/endpoints/{id}` — remove endpoint (registry bearer token).\n\nSite-agent API (separate per-site bearer token): `GET /v1/radio/capabilities`, `GET /v1/radio/status`, and `POST /v1/radio/tests/ping`.

A heartbeat older than `RTTPING_STALE_AFTER_S` (default 45 seconds) is
reported as offline. This initial registry is in-memory: restart loses entries.
Use a persistent database before production deployment.

## Capability and safety rules

- RX, IQ streaming, chirp support and TX authorization are separate fields.
- TX defaults to disabled. A driver advertising TX does not grant permission.
- The registry does not send RF commands, proxy IQ, or claim that a remote radio
  is reachable merely because it is registered.
- Do not expose raw RTL-TCP or HackRF control ports to the public internet.
  Place a narrowly scoped authenticated SDR agent/API in front of them.
- RTT-Ping reports IP/network RTT separately from sample-timeline RF RTT.

## Tests

```bash
cd remote-sdr
pip install -r requirements.txt
pytest -q
```

This is a control-plane registry, not yet the remote IQ streaming or radio-agent
implementation.
