# Architecture

    Android app
      HTTPS SDR WebView (user supplies the real receiver URL)
      Bluetooth Classic RFCOMM SPP
        serial bridge / companion host
          rtt_ping.py
            RTL-TCP receive capture
            HackRF transmit command
          level1_rf_daemon.py
            chirp PHY / sample decoding
            ChaCha20-Poly1305 MAC + replay window
            local HTTP/SSE event feed

    Ephemeral-link service
      token_service: expiring opaque session tokens
      session_gateway: create/read/publish/revoke API
      event_stream: in-memory SSE fan-out

The supplied chirp PHY, MAC frame, replay protection and sample-timeline RTT code remain in the RF engine. Android currently controls the existing daemon over an SPP serial bridge; it does not execute Python or directly drive SDR USB hardware. The temporary-link prototype shares event metadata only, not live IQ samples or remote hardware control.

Security and deployment boundaries:
- Public sessions are read-only; private sessions are owner-token-only.
- Tokens are one-time returned and stored as SHA-256 digests; expiry and revocation are checked on requests.
- The demo server binds to loopback. Internet deployment requires TLS, rate limits, origin controls, persistent event transport, monitoring and hardened operations.
- RF keys are independent of web-session tokens and must be provisioned out of band.
- Transmission must be explicitly enabled and operated only where permitted.
