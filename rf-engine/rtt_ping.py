#!/usr/bin/env python3
"""Chirp ping over RF: transmit a sealed chirp frame, listen on rtl_tcp for the echo, report round-trip time.

Roles (each needs level1_rf_daemon.py in the same folder and the same 32-byte key file):
  pinger:    python3 rtt_ping.py --node 1 --rtl 192.168.1.20:1234 --fs 250000 --freq 903.9e6
  responder: python3 rtt_ping.py --node 2 --rtl 192.168.1.21:1234 --fs 250000 --freq 903.9e6 --respond
RX uses an RTL-SDR served by `rtl_tcp -a 0.0.0.0` (receive only). TX uses a HackRF via hackrf_transfer
(override with --tx-cmd). RTT is measured in the receiver's sample timeline: the pinger's own leakage is the
start marker and the responder's reply is the stop marker, so TX start-up latency cancels out.
Optional Bluetooth SPP control: --spp /dev/rfcomm0 accepts lines "PING <sf>" and answers with JSON lines.
"""
import argparse, json, os, socket, struct, subprocess, sys, threading, time
import numpy as np
import level1_rf_daemon as L

PING, PONG = 0x10, 0x11

class RtlTcp:
    def __init__(self, hostport, fs, freq, gain_db):
        host, port = hostport.rsplit(":", 1)
        self.s = socket.create_connection((host, int(port)), timeout=5)
        hdr = self._recvn(12)
        if hdr[:4] != b"RTL0": raise RuntimeError("not an rtl_tcp server")
        self.tuner = struct.unpack(">I", hdr[4:8])[0]
        for c, v in ((0x02, fs), (0x01, int(freq)), (0x03, 1), (0x04, int(gain_db * 10)), (0x08, 0)):
            self.cmd(c, v)
        self.s.settimeout(2)
    def cmd(self, c, v): self.s.sendall(struct.pack(">BI", c, v))
    def _recvn(self, n):
        b = b""
        while len(b) < n:
            d = self.s.recv(n - len(b))
            if not d: raise ConnectionError("rtl_tcp closed")
            b += d
        return b
    def read(self, n=1 << 16):
        try: return self.s.recv(n)
        except socket.timeout: return b""

class Capture(threading.Thread):
    """Reads rtl_tcp, decimates to 125 kHz, appends to a growing buffer."""
    def __init__(self, sdr, fs):
        super().__init__(daemon=True); self.sdr = sdr; self.dec = L.Decimator(fs)
        self.chunks, self.lock, self.stop, self.err = [], threading.Lock(), False, None
    def run(self):
        try:
            while not self.stop:
                raw = self.sdr.read()
                if raw:
                    x = self.dec.push(L.to_complex(raw[: len(raw) // 2 * 2], "cu8"))
                    with self.lock: self.chunks.append(x)
        except Exception as e: self.err = e
    def snapshot(self):
        with self.lock:
            if len(self.chunks) > 1: self.chunks = [np.concatenate(self.chunks)]
            return self.chunks[0] if self.chunks else np.empty(0, np.complex64)

def scan(x, accept):
    out, i = [], 0
    while i < len(x):
        r = L.try_decode(x[i:], accept)
        if r[0] == "frame":
            ev = dict(r[1]); ev["abs_start"] = i + ev["start"]; ev["abs_end"] = i + r[2]; out.append(ev); i += r[2]
        elif r[0] == "bad": i += r[1]
        else: break
    return out

def transmit(frame, sf, args):
    from scipy.signal import resample_poly
    sig = np.concatenate([np.zeros(500, np.complex64), L.modulate(frame, sf), np.zeros(500, np.complex64)])
    up = resample_poly(sig, 8, 1); up = up / np.abs(up).max() * 100
    iq = np.empty(2 * len(up), np.int8); iq[0::2] = np.round(up.real); iq[1::2] = np.round(up.imag)
    path = f"/tmp/chirp_{os.getpid()}.cs8"; iq.tofile(path)
    cmd = args.tx_cmd.format(file=path, freq=int(args.freq), txgain=args.tx_gain)
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)

def ping_once(args, cap, tx_mac, lst_mac, sf, seq):
    cap.snapshot(); base = len(cap.snapshot())
    frame = tx_mac.seal(bytes([PING, seq, 0, 0]))
    threading.Thread(target=transmit, args=(frame, sf, args), daemon=True).start()
    t0 = time.monotonic(); marker = pong = None
    while time.monotonic() - t0 < args.timeout:
        time.sleep(0.25)
        if cap.err: raise cap.err
        for ev in scan(cap.snapshot()[max(0, base - 4096):], lst_mac.accept):
            if ev["status"] != "ok": continue
            pl = bytes.fromhex(ev["payload"])
            if ev["node"] == args.node and pl[:2] == bytes([PING, seq]): marker = ev
            if ev["node"] != args.node and pl[:2] == bytes([PONG, seq]): pong = ev
        if pong: break
    if not pong: return {"returned": False, "seq": seq, "sf": sf, "heard_own_tx": bool(marker)}
    res = {"returned": True, "seq": seq, "sf": sf, "from_node": pong["node"], "snr_db": pong["snr_db"],
           "cfo_hz": pong["cfo_hz"], "next_sf": pong["next_sf"]}
    if marker:
        res["rtt_ms"] = round((pong["abs_start"] - marker["abs_start"]) / L.BW * 1000 - args.turnaround_ms, 2)
        res["note"] = "rtt = pong start - ping start in the RX sample timeline, minus responder turnaround"
    else: res["note"] = "reply heard but own TX marker not heard; no RTT"
    return res

def respond(args, cap, tx_mac, lst_mac):
    seen = 0
    while True:
        time.sleep(0.2)
        if cap.err: raise cap.err
        x = cap.snapshot()
        for ev in scan(x[seen:], lst_mac.accept):
            if ev["status"] != "ok": continue
            pl = bytes.fromhex(ev["payload"])
            if pl[0] == PING and ev["node"] != args.node:
                time.sleep(args.turnaround_ms / 1000)
                transmit(tx_mac.seal(bytes([PONG, pl[1], 0, 0])), ev["sf"], args)
                print(json.dumps({"replied_to": ev["node"], "seq": pl[1], "sf": ev["sf"], "snr_db": ev["snr_db"]}), flush=True)
        seen = max(0, len(x) - 8192)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rtl", required=True); p.add_argument("--fs", type=int, default=250000)
    p.add_argument("--freq", type=float, default=903.9e6); p.add_argument("--gain", type=float, default=30.0)
    p.add_argument("--node", type=int, default=1); p.add_argument("--key", default="lweb.key")
    p.add_argument("--state", default="rtt_state.json"); p.add_argument("--sf", type=int, default=8)
    p.add_argument("--count", type=int, default=3); p.add_argument("--timeout", type=float, default=6.0)
    p.add_argument("--turnaround-ms", type=float, default=300.0)
    p.add_argument("--tx-cmd", default="hackrf_transfer -t {file} -f {freq} -s 1000000 -x {txgain}")
    p.add_argument("--tx-gain", type=int, default=0); p.add_argument("--respond", action="store_true")
    p.add_argument("--spp", help="serial/RFCOMM device for Bluetooth SPP control, e.g. /dev/rfcomm0")
    args = p.parse_args()
    key = L.load_key(args.key)
    tx_mac, lst_mac = L.Mac(key, args.state, args.node), L.Mac(key, args.state + ".rx", 99)
    cap = Capture(RtlTcp(args.rtl, args.fs, args.freq, args.gain), args.fs); cap.start(); time.sleep(1.0)
    if args.respond: return respond(args, cap, tx_mac, lst_mac)
    if args.spp:
        import serial
        port = serial.Serial(args.spp, 115200, timeout=1); seq = 0
        while True:
            line = port.readline().decode(errors="ignore").strip()
            if line.startswith("PING"):
                seq = (seq + 1) & 0xFF; sf = int(line.split()[1]) if len(line.split()) > 1 else args.sf
                port.write((json.dumps(ping_once(args, cap, tx_mac, lst_mac, sf, seq)) + "\n").encode())
    for i in range(args.count):
        print(json.dumps(ping_once(args, cap, tx_mac, lst_mac, args.sf, i + 1)), flush=True)

if __name__ == "__main__":
    main()