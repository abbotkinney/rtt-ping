# RTT-Ping learning MCPs

This package exposes two complementary MCP servers over the existing RF engine:

- Encoding learner: `python -m learning_mcp.encoder`
- Recognition/decoding learner: `python -m learning_mcp.decoder`

Install the MCP SDK and engine dependencies:

```sh
python -m pip install -r rf-engine/requirements.txt
python -m pip install -r rf-engine/learning_mcp/requirements.txt
```

Both servers use `level1_rf_daemon.py` as the canonical PHY implementation. They do not define a new chirp waveform, MAC frame, key format, or protocol. Configure `RTTPING_CORPUS` to choose the evidence directory (default: `learning-corpus`). Evidence records carry a SHA-256 digest and an explicit origin: `synthetic`, `captured`, or `derived`. Synthetic baseband output is never represented as a hardware capture.

The first encoder tool accepts an already-formed 25-byte MAC frame and returns deterministic complex64 baseband IQ. The decoder accepts complex64 baseband IQ and can report authenticated frames only when given the matching 32-byte key. The current decoder requires 125 kHz baseband IQ; it does not tune a radio, resample arbitrary captures, classify unrelated chirp PHYs, or infer missing keys. Without a key it records the IQ artifact but reports it as not decoded.

For MCP clients, configure two stdio servers with working directory at the repository root and commands:

```sh
python -m learning_mcp.encoder
python -m learning_mcp.decoder
```

Run offline tests:

```sh
PYTHONPATH=rf-engine pytest -q rf-engine/tests
```
