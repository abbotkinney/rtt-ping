# Dechirping and pulse-compression research

This module collects mathematical notes and reproducible, receive-side/offline
simulations for:

- FMCW stretch processing (dechirping) and beat-frequency range estimation.
- Hyperbolic-FM (HFM) phase behavior under ideal wideband Doppler time scaling.
- Frank and P4 polyphase pulse-compression autocorrelation examples.
- A synthetic two-target FMCW range-Doppler example.

## Boundary with the canonical RF engine

This is an **offline DSP research module**, not a second RTT-Ping PHY. It does
not modify `level1_rf_daemon.py`, `rtt_ping.py`, the authenticated frame
format, keys, replay protection, sample-timeline RTT calculation, or the
learning-MCP evidence schema. It does not claim to identify or decode arbitrary
signals. Any future integration with captured IQ must use an explicit,
versioned adapter and preserve the source capture plus provenance.

## Layout

- `math.md` — derivations, sign conventions, assumptions, and limitations.
- `simulate_dechirping.py` — deterministic synthetic P4/Frank and FMCW demos.
- `references.md` — historical references and source-quality notes.
- `requirements.txt` — optional dependencies for this module.

## Run

From the repository root:

```sh
python -m pip install -r rf-engine/learning_mcp/dechirping/requirements.txt
python rf-engine/learning_mcp/dechirping/simulate_dechirping.py
```

The simulation is synthetic. It does not access an SDR, transmit RF, or prove
that a real-world signal uses any particular waveform or protocol. The plots
are illustrative; parameters and noise seed are fixed for reproducibility.

## Integration status

The first version is deliberately isolated under `rf-engine/learning_mcp/`.
It can later accept a documented IQ artifact through the existing evidence
corpus, but should not silently reinterpret CU8/CS8/CF32 data, change sample
rates, or merge waveform hypotheses into authenticated protocol identity.
