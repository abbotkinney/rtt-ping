# RTT-Ping learning MCPs

Four MCP servers share the canonical RF engine and evidence corpus:

- Encoding learner: `python -m learning_mcp.encoder`
- Recognition/decoding learner: `python -m learning_mcp.decoder`
- Challenge/corpus coordinator: `python -m learning_mcp.challenge`
- Receive-only capture intake: `python -m learning_mcp.capture`

Install engine dependencies and the optional MCP SDK:

```sh
python -m pip install -r rf-engine/requirements.txt
python -m pip install -r rf-engine/learning_mcp/requirements.txt
```

All servers use `level1_rf_daemon.py` as the only PHY implementation. No second waveform, MAC frame, key format or protocol is introduced. Set `RTTPING_CORPUS` to choose the shared evidence directory (default `learning-corpus`).

Evidence manifests use `rttping.evidence.v1`, SHA-256 payload digests and explicit provenance: `synthetic`, `captured` or `derived`. Binary payloads and JSON manifests share an artifact UUID. The coordinator can list/filter records and verify payload integrity. Generated IQ is always synthetic; it is never labeled a hardware capture.

The encoder accepts an existing 25-byte MAC frame and returns complex64 baseband IQ. The decoder accepts complex64 baseband IQ at 125 kHz and reports frames only when PHY detection and ChaCha20-Poly1305 authentication both succeed. A matching 32-byte key is required. It does not tune radios, resample arbitrary sample rates, classify unrelated chirp PHYs or infer missing keys.

The capture intake server preserves original CU8/CS8/CF32 IQ as `captured`, then derives complex64 125 kHz IQ as `derived` using the engine's existing integer-ratio decimator. It does not tune a radio or frequency-shift an off-center capture; supplied sample metadata is not independently verified. The normalized output can be passed to the decoder.

The challenge coordinator performs a complete software loop: MAC frame creation, PHY modulation, deterministic simulated channel (noise, timing offset and carrier offset), PHY decoding and MAC authentication. It stores the synthetic IQ plus expected/recovered payload and simulation parameters. This is an offline simulation, not an over-the-air measurement. Reusing the same seed and parameters reproduces the same IQ.

Configure three stdio MCP servers with working directory at the repository root:

```sh
python -m learning_mcp.encoder
python -m learning_mcp.decoder
python -m learning_mcp.challenge
```

Run offline tests: `PYTHONPATH=rf-engine pytest -q rf-engine/tests`.
