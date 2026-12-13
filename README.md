# RTT Ping

RF chirp ping / pong implementation and Level 1 RF daemon.

## Source files

- `rf-engine/rtt_ping.py` — RTL-TCP receive path, HackRF transmit path, chirp PING/PONG, sample-timeline RTT calculation, optional Bluetooth SPP serial control.
- `rf-engine/level1_rf_daemon.py` — chirp modulation/demodulation, authenticated ChaCha20-Poly1305 framing, replay tracking, adaptive spreading-factor recommendation, sample decimation, SSE event feed, and self-test.

## Requirements

Python 3.10+ is recommended. Install dependencies:

```sh
python -m pip install -r rf-engine/requirements.txt
```

## Run the daemon self-test

```sh
cd rf-engine
python level1_rf_daemon.py --selftest
```

## RF operation notes

The original scripts expect an RTL-SDR exposed through `rtl_tcp` for reception and a HackRF / `hackrf_transfer` for transmission. Both nodes must share the same 32-byte key file through a trusted channel. Keep transmit frequency, power, duty cycle, and antenna configuration within applicable local regulations. The default 903.9 MHz setting is not universally authorized for every device, location, or operating mode.

## Status

This commit uploads the two supplied Python source files unchanged, plus this README and the Python dependency list. It does not yet constitute an Android APK or a deployed public service.
