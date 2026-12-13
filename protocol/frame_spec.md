# RF frame and PHY notes

This documents the existing implementation in rf-engine/level1_rf_daemon.py; it does not replace the PHY.

- Bandwidth constant: 125 kHz.
- Base synchronization spreading factor: SF8.
- Preamble: 8 up-chirps, 2 down-chirps (SFD), then one encoded header symbol.
- Header carries SF and complemented SF nibble.
- Payload: 25-byte authenticated MAC frame, Gray-coded into chirp symbols at SF8–SF12.
- MAC frame: node ID (1 byte) | counter (4 bytes) | ChaCha20-Poly1305 ciphertext (4-byte payload plus 16-byte tag).
- Nonce: node ID, three zero bytes, then 64-bit big-endian counter; AAD is node ID plus 32-bit big-endian counter.
- Replay tracking: per-node 64-counter sliding bitmap.
- Adaptive SF recommendation uses the source SNR threshold table and 3 dB margin.

RTT ping payload types in rtt_ping.py are PING=0x10 and PONG=0x11. RTT uses detected sample positions in the receiver sample timeline and subtracts configured responder turnaround.
