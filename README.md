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

The app accepts an HTTPS SDR site URL, can connect to a paired Bluetooth SPP bridge, queries the remote SDR registry, and can send an authenticated remote RF PING to a selected site agent. The agent runs the existing chirp ping engine with fixed site configuration. Registry discovery is metadata-only; the agent does not yet provide remote IQ streaming. The app does not yet package or execute the Python RF engine, and does not directly operate SDR hardware over USB.

## Remote SDR registry

See [remote-sdr/README.md](remote-sdr/README.md) and [protocol/remote_sdr_api.md](protocol/remote_sdr_api.md). The registry exposes authenticated endpoint registration, catalog and heartbeat APIs. The site agent exposes authenticated capabilities/status and bounded chirp-ping execution. WireGuard-routed sites can be listed by their HTTPS overlay address, provided the Android client has the corresponding WireGuard route and trusts the site certificate. The registry does not proxy IQ or execute RF commands. Run its tests with `cd remote-sdr && pip install -r requirements.txt && pytest -q`.

## Temporary session service

    python -m pip install -r ephemeral-links/requirements.txt
    PYTHONPATH=ephemeral-links uvicorn session_gateway.app:app --host 127.0.0.1 --port 8787

Public sessions are read-only. Private sessions require the owner token. Tokens are high-entropy, expire after 60 seconds to 24 hours, and are stored as SHA-256 digests. The prototype currently streams event metadata in memory; it is not a deployed public service and does not proxy IQ samples or expose remote transmit controls.

## RF safety and authorization

The default frequency in the original script is a software setting, not authorization to transmit. Verify local band rules, device certification, power, antenna and duty-cycle limits before any RF transmission.

## Current implementation status

Implemented in source: Android controller scaffold, paired-device SPP control, HTTPS-only SDR WebView, authenticated remote SDR catalog discovery, Android remote RF PING client and bounded IQ capture, SQLite-persistent registry, automatic site heartbeats, authenticated site-agent APIs, operator-gated RF transmit, responder service unit, temporary token service, owner-authenticated session publish/revoke, SSE fan-out, protocol documentation and CI workflows.

Not yet complete: IQ decoding/DSP visualization and continuous streaming, registry high-availability/backup automation, on-device Python runtime/daemon supervision, direct USB SDR support, actual RF tests through remote endpoints, internet deployment, persistent distributed event streaming, rate limiting, end-to-end hardware tests and a signed release APK. CI workflows must run successfully before treating the build as verified.
