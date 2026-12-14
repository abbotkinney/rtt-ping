# RTT Ping

RTT Ping is a modular RF chirp ping/pong project. The canonical repository separates the Android controller, the original Python RF engine and temporary session-sharing infrastructure.

## Repository modules

- **android/** — native Android app scaffold with an HTTPS SDR WebView and Bluetooth Classic RFCOMM SPP controller.
- **rf-engine/** — original chirp PHY, authenticated RF framing, replay protection, RTL-TCP receive capture, HackRF transmit path and sample-timeline RTT logic.
- **ephemeral-links/** — expiring public/private session tokens, owner-only event publishing/revocation and SSE fan-out.
- **protocol/** — RF frame, temporary session API and remote SDR endpoint contract.
- **remote-sdr/** — authenticated multi-site registry, per-site chirp-ping agent, responder systemd unit and site configuration template.
- **docs/** — architecture and security boundaries.
- **.github/workflows/** — Android build and Python test workflows.

## RF engine setup

    python -m pip install -r rf-engine/requirements.txt
    PYTHONPATH=rf-engine pytest -q rf-engine/tests
    python rf-engine/level1_rf_daemon.py --selftest

The original RF source files are preserved. The tests cover authenticated frame acceptance, tamper rejection and replay rejection.

## Android app

Open the android/ directory in Android Studio or build it with Gradle:

    gradle -p android assembleDebug

The app can query an authenticated multi-site registry, inspect a selected site's capabilities/status, send an authenticated remote RF PING, and request a bounded receive-only IQ capture. IQ captures are stored as raw RTL-SDR CU8 files in app-private cache and accompanied by basic DC/RMS/sample-duration diagnostics. The app does not yet package or execute the Python RF engine, decode IQ, render a waterfall, or directly operate SDR hardware over USB.

## Remote SDR registry

See [remote-sdr/README.md](remote-sdr/README.md) and [protocol/remote_sdr_api.md](protocol/remote_sdr_api.md). The registry persists authenticated endpoint records in SQLite and exposes registration, catalog and heartbeat APIs. Site agents can post automatic 15-second heartbeats. Each site agent exposes authenticated capabilities/status, bounded chirp-ping execution and one-shot raw CU8 IQ capture sessions. WireGuard-routed sites can be reached through their HTTPS overlay address when the Android device has the route and trusts the certificate. The registry does not proxy IQ or execute RF commands. Run its tests with `cd remote-sdr && pip install -r requirements.txt && pytest -q`.

## Temporary session service

    python -m pip install -r ephemeral-links/requirements.txt
    PYTHONPATH=ephemeral-links uvicorn session_gateway.app:app --host 127.0.0.1 --port 8787

Public sessions are read-only. Private sessions require the owner token. Tokens are high-entropy, expire after 60 seconds to 24 hours, and are stored as SHA-256 digests. The prototype currently streams event metadata in memory; it is not a deployed public service and does not proxy IQ samples or expose remote transmit controls.

## RF safety and authorization

The default frequency in the original script is a software setting, not authorization to transmit. Verify local band rules, device certification, power, antenna and duty-cycle limits before any RF transmission.

## Current implementation status

Implemented in source: Android controller scaffold, paired-device SPP control, HTTPS-only SDR WebView, authenticated multi-site discovery and capability inspection, remote RF PING, bounded IQ capture with CU8 file storage and sample diagnostics, SQLite-persistent registry, automatic site heartbeats, authenticated site-agent APIs, operator-gated RF transmit, registry, site-agent and responder systemd units, temporary token service, owner-authenticated session publish/revoke, SSE fan-out, protocol documentation and CI workflows.

Not yet complete: general-purpose IQ classification beyond this project's PHY, decoding of arbitrary sample rates and unrelated chirp protocols, DSP visualization (waterfall), long-lived continuous IQ sessions, registry high-availability/automated backup, on-device Python runtime/daemon supervision, direct USB SDR drivers, real RF tests through configured remote sites, internet deployment, persistent distributed event streaming, rate limiting, end-to-end hardware tests and a signed release APK. CI workflows must run successfully before treating the build as verified.


## Paired learning MCPs

The optional learning MCPs live in [rf-engine/learning_mcp](rf-engine/learning_mcp/README.md). They expose separate encoding and recognition/decoding servers while sharing the canonical RF engine and a provenance-aware evidence corpus. They do not introduce a second PHY or change the existing frame format. Install their optional MCP dependency with `python -m pip install -r rf-engine/learning_mcp/requirements.txt`. The encoder produces software-generated complex64 baseband IQ; the decoder accepts supported baseband IQ and authenticates frames only when supplied the matching key. Synthetic artifacts are explicitly marked and are not hardware captures.


### Chirp Discovery

The optional `rf-engine/learning_mcp/discovery.py` service searches complex baseband IQ for candidate quadratic up/down chirps across SF5-SF14. It preserves observations in the shared evidence corpus and separates waveform resemblance from protocol identity. It does not change the canonical PHY or frame format; an RTT-Ping identification still requires successful canonical decode and MAC authentication. See [the learning MCP guide](rf-engine/learning_mcp/README.md).
