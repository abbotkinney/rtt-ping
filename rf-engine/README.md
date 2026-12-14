# RF engine

The original rtt_ping.py and level1_rf_daemon.py remain the RF implementation. The Android app communicates with the optional SPP serial loop in rtt_ping.py; that loop uses the existing RTL-TCP receive and HackRF transmit paths.

Install and test:

    python -m pip install -r requirements.txt
    PYTHONPATH=. pytest -q tests
    python level1_rf_daemon.py --selftest

RF transmission is active hardware transmission. Verify frequency, power, duty cycle, antenna configuration and local authorization before operating. The source default frequency is a software default, not a determination that transmission is lawful for every device, location or operating mode.


## Learning MCPs

See [learning_mcp/README.md](learning_mcp/README.md) for the paired encoding and recognition/decoding MCPs. They share this implementation and do not introduce another PHY. Their optional MCP SDK dependency is installed separately.
