# Remote SDR Network (RTT-Ping)

This directory contains two separate services:

- **Registry** — authenticated catalog of digital SDR sites, endpoint metadata,
  health and advertised capabilities.
- **Site agent** — per-radio-host API for capabilities, status and an
  authenticated chirp PING using the existing RF engine.

The registry does not carry IQ or RF commands. The site agent does not expose
raw RTL-TCP or arbitrary shell execution.

## 1. Run the registry

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r remote-sdr/requirements.txt
export RTTPING_REGISTRY_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uvicorn registry:app --app-dir remote-sdr --host 127.0.0.1 --port 8788
```

Put it behind TLS before exposing it beyond localhost. The registry bearer
token is required for endpoint reads and writes. The Android client uses it
only to retrieve the private endpoint catalog.

## 2. Run a site agent

Install both the site API dependencies and RF engine dependencies on the SDR
host:

```bash
python -m pip install -r remote-sdr/requirements.txt -r rf-engine/requirements.txt
export RTTPING_AGENT_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export RTTPING_RTL="127.0.0.1:1234"
export RTTPING_FREQ_HZ="903900000"
export RTTPING_SAMPLE_RATE="250000"
export RTTPING_NODE_ID="2"
export RTTPING_KEY_FILE="/etc/rtt-ping/site.key"
uvicorn agent:app --app-dir remote-sdr --host 127.0.0.1 --port 9443
```

Put the agent behind TLS and a firewall. The agent runs the existing
`rf-engine/rtt_ping.py` with fixed site configuration. The API accepts no
caller-supplied frequency, gain, shell command or device path.

## 3. Register a remote site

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
      "rx":true,"tx":false,"iq_stream":false,
      "chirp_ping":false,"frequencies_hz":[903900000],
      "sample_rates_hz":[250000],"bandwidths_hz":[125000],
      "tx_authorized":false
    }
  }'
```

The `base_url` is the site-agent URL. A WireGuard address is reachable only
when the client has the corresponding route and the agent presents a trusted
TLS certificate. WireGuard supplies IP reachability; it does not provide SDR
discovery, application authentication, IQ transport or RF protocol semantics.

## 4. Use the Android client

1. Enter the registry HTTPS URL and registry bearer token.
2. Tap **Refresh SDR network** to load the authenticated endpoint catalog.
3. Select the desired SDR site.
4. Enter that site's separate agent bearer token.
5. Tap **Send remote RF PING**.

The Android client sends the selected spreading factor to
`POST /v1/radio/tests/ping`. The registry token is never sent to the site
agent. The app also has an optional open-URL action for sites that separately
provide a web UI at their base URL.

## 5. RF transmit policy and responder

The site agent defaults to receive-only and rejects ping requests. Chirp
transmission is enabled only when all of the following are true:

- The site operator sets `RTTPING_ALLOW_TX=true`.
- The site operator separately sets `RTTPING_TX_AUTHORIZED=true`.
- `hackrf_transfer` is installed.
- The site's fixed RTL-TCP target, frequency, key file and operating limits
  are configured.

These are site-owner controls, not permissions granted by registry membership.
Verify local radio rules and hardware constraints before enabling RF transmit.

The other RF site must run the existing responder mode with the matching
network key, its own fixed configuration and operator authorization:

```bash
python rf-engine/rtt_ping.py --rtl HOST:PORT --fs 250000 --freq HZ \
  --node NODE --key /etc/rtt-ping/site.key --respond
```

A systemd unit is provided at `remote-sdr/rtt-ping-responder.service`. Copy
`remote-sdr/site.env.example` to `/etc/rtt-ping/site.env`, set the site's
fixed values, provision the key securely, install the unit under
`/etc/systemd/system/`, and enable it only at an authorized site. Do not
expose RTL-TCP or raw HackRF control ports publicly.

## API

Registry (registry bearer token for all endpoint operations):

- `GET /healthz` — service health.
- `GET /v1/endpoints` — authenticated endpoint catalog.
- `GET /v1/endpoints/{id}` — one endpoint.
- `POST /v1/endpoints` — register endpoint.
- `PUT /v1/endpoints/{id}/heartbeat` — update health.
- `DELETE /v1/endpoints/{id}` — remove endpoint.

Site agent (separate per-site bearer token):

- `GET /healthz` — service health.
- `GET /v1/radio/capabilities` — actual configured capabilities.
- `GET /v1/radio/status` — site health and ping busy state.
- `POST /v1/radio/tests/ping` — run one bounded chirp ping.

## Current limitations

- Registry storage is in-memory; a restart loses registrations.
- The heartbeat API exists, but a persistent site heartbeat daemon is not yet
  included.
- Remote IQ streaming and long-lived capture sessions are not implemented.
- The site agent does not yet manage responder lifecycle; use the provided
  systemd service on the responder host.
- A registered endpoint does not prove it is online or reachable. The client
  must have the required network route and trusted TLS chain.
- Network RTT and RF sample-timeline RTT remain distinct metrics.

## Tests

```bash
cd remote-sdr
pip install -r requirements.txt
pytest -q
```
