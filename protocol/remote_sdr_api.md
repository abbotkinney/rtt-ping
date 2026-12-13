# RTT-Ping Remote SDR Endpoint Contract v1

## Roles

1. **RTT-Ping client** — Android or browser; manages a catalog of SDR sites.
2. **Registry** — stores endpoint metadata and liveness. It never carries IQ.
3. **SDR agent** — runs beside a radio server and owns the radio driver.
4. **RF engine** — existing chirp PHY and sample-timeline measurement code.

Registry read/write endpoints require the registry bearer token. The Android client uses it to fetch the private catalog; the token is not sent to site agents. A registry URL and an SDR agent URL are distinct. The client resolves a registry
record, then connects directly to the agent over HTTPS/WSS. For private sites,
the client must already have a route (for example WireGuard).

## Registry record

```json
{
  "id": "opaque-registry-id",
  "name": "Roof SDR",
  "base_url": "https://10.8.0.4:9443",
  "transport": "wireguard",
  "site_id": "roof-site",
  "health": "online",
  "online": true,
  "capabilities": {
    "rx": true,
    "tx": false,
    "iq_stream": true,
    "chirp_ping": false,
    "modulations": [],
    "frequencies_hz": [903900000],
    "sample_rates_hz": [250000],
    "bandwidths_hz": [125000],
    "tx_authorized": false
  }
}
```

## Agent API target

The next SDR-agent milestone implements these endpoints on each radio host:

- `GET /v1/radio/capabilities` — actual driver and radio capabilities.
- `GET /v1/radio/status` — tuner, stream and health state.
- `POST /v1/radio/iq/sessions` — authenticated, bounded receive-only IQ session.
- `GET /v1/radio/iq/sessions/{id}` — session status/metadata.
- `GET /v1/radio/iq/sessions/{id}/stream` — one-shot binary RTL-TCP CU8 stream.
- `DELETE /v1/radio/iq/sessions/{id}` — stop a receive session.
- `POST /v1/radio/tests/ping` — authenticated ping request; transmit requires
  independent server-side allowlist, operator permission and configured limits.

All agent endpoints require TLS and per-site bearer credentials. Current IQ
sessions are receive-only raw RTL-TCP CU8, use the site-fixed frequency and
sample rate, and have bounded duration (30 seconds), concurrent-session count
(two), and byte budget (default 8 MiB, hard maximum 64 MiB). The stream is
one-shot and does not include a decoder or waterfall yet. Do not
accept arbitrary shell commands, arbitrary device paths, or caller-supplied
transmit command strings.

## Metrics

Never collapse these into one RTT:

- `network_rtt_ms`: client-to-agent IP/application round trip.
- `rf_sample_rtt_ms`: difference between detected ping and pong positions in
  the receiver's sample timeline, minus configured responder turnaround.
- `packet_success_ratio`, `snr_db`, `cfo_hz`, `decode_status`: RF results
  only when measured by the RF engine.

## Security

Registry bearer token is used only for registry administration. SDR-agent
credentials are separate and scoped per site/client. Public catalog responses
must never contain credentials, private keys, owner tokens or radio control
secrets. A registered endpoint is not automatically trusted or authorized to
transmit. The optional site heartbeat uses a separate configured registry
bearer token and endpoint ID; the Android client never receives that token.
