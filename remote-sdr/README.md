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

For a persistent Linux host, copy `remote-sdr/registry.env.example` to
`/etc/rtt-ping/registry.env`, generate a unique registry token, and set the
database path to `/var/lib/rtt-ping/registry.sqlite3`. Install
`remote-sdr/rtt-ping-registry.service` into `/etc/systemd/system/` and enable
it. The unit binds to localhost; use a TLS reverse proxy for external access.
Back up the SQLite database regularly.

## 2. Run a site agent

Install both the site API dependencies and RF engine dependencies on the SDR
host:

```bash
python -m pip install -r remote-sdr/requirements.txt -r rf-engine/requirements.txt
export RTTPING_AGENT_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export RTTPING_RTL="127.0.0.1:1234"
export RTTPING_FREQ_HZ="903900000"
export RTTPING_SAMPLE_RATE="250000"
export RTTPING_RX_GAIN="30"
export RTTPING_NODE_ID="2"
export RTTPING_KEY_FILE="/etc/rtt-ping/site.key"
# Optional: configure automatic 15-second registry heartbeats after registering this site.
export RTTPING_REGISTRY_URL="https://registry.example.net"
export RTTPING_REGISTRY_TOKEN="same-registry-admin-token"
export RTTPING_REGISTRY_ENDPOINT_ID="id-returned-by-registration"
uvicorn agent:app --app-dir remote-sdr --host 127.0.0.1 --port 9443
```

For a persistent Linux deployment, create the `rttping` service account,
install the project at `/opt/rtt-ping`, create its virtual environment at
`/opt/rtt-ping/.venv`, copy the site environment template to
`/etc/rtt-ping/site.env`, and provision the key file with restrictive
permissions. Install `remote-sdr/rtt-ping-agent.service` into
`/etc/systemd/system/`, then enable it with systemd. The unit binds only to
localhost; publish it through a TLS reverse proxy or expose it only on a
trusted WireGuard interface. The agent service and responder service use
separate persistent state files under `/var/lib/rtt-ping`.

Put the agent behind TLS and a firewall. The agent runs the existing
`rf-engine/rtt_ping.py` with fixed site configuration. The API accepts no
caller-supplied frequency, gain, shell command or device path. When the three
optional registry variables are configured, the agent posts an authenticated
heartbeat every 15 seconds. Registry records persist in SQLite at
`RTTPING_REGISTRY_DB` (default `rttping-registry.sqlite3`). Back up that file.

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

## 5. Receive-only IQ capture

The agent supports short, bounded raw RTL-SDR sample captures:

1. `POST /v1/radio/iq/sessions` with `{"duration_s":5}`.
2. `GET /v1/radio/iq/sessions/{id}` for session metadata/state.
3. `GET /v1/radio/iq/sessions/{id}/stream` with the same site bearer token
   to receive binary RTL-TCP CU8 samples.
4. `DELETE /v1/radio/iq/sessions/{id}` to request an early stop.

Captures use the site's fixed center frequency and sample rate. Default byte
budget is 8 MiB (configurable with `RTTPING_IQ_MAX_BYTES`, hard-capped at
64 MiB); duration is limited to 30 seconds and concurrent sessions to two.
The stream is receive-only and is not decoded, demodulated or persisted by the
agent. Android's **Capture 5-second IQ** action saves the CU8 bytes in its
app-private cache directory. CU8 is unsigned interleaved I/Q (one byte I,
one byte Q); it is not audio or decoded packets.

## 6. RF transmit policy and responder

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

The registry, agent and responder units are `remote-sdr/rtt-ping-registry.service`, `remote-sdr/rtt-ping-agent.service` and `remote-sdr/rtt-ping-responder.service`. Copy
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
- `POST /v1/radio/iq/sessions` — create bounded receive-only IQ capture.
- `GET /v1/radio/iq/sessions/{id}` — inspect capture state and metadata.
- `GET /v1/radio/iq/sessions/{id}/stream` — stream raw CU8 IQ bytes once.
- `DELETE /v1/radio/iq/sessions/{id}` — stop a capture.
- `POST /v1/radio/tests/ping` — run one bounded chirp ping.

## Current limitations

- Registry storage uses SQLite; configure and back up `RTTPING_REGISTRY_DB` for durable deployments. A systemd unit and environment template are included.
- Automatic site heartbeats are supported when registry URL, token and endpoint ID are configured on the agent.
- IQ streaming is bounded raw RTL-TCP CU8 capture only; IQ decoding, DSP visualization, long-lived sessions and remote TX IQ streams are not implemented.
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
