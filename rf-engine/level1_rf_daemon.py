#!/usr/bin/env python3
"""Level 1 RF daemon (v2): real sample input, sync search, replay-safe AEAD framing, SSE feed.

Receive:  rtl_sdr -f 903.9e6 -s 250000 -g 40 - | python3 level1_rf_daemon.py --fmt cu8 --fs 250000
          hackrf_transfer -r - -f 903.9e6 -s 2000000 | python3 level1_rf_daemon.py --fmt cs8 --fs 2000000
          python3 level1_rf_daemon.py --file capture.cu8 --fmt cu8 --fs 250000
Emit:     python3 level1_rf_daemon.py --emit burst.cs8 --payload 01020304 --sf 8
Test:     python3 level1_rf_daemon.py --selftest
Needs: numpy, scipy (emit only), cryptography. Runs unrooted (Termux or desktop Linux).
"""
import argparse, asyncio, hashlib, hmac, json, math, os, sys, tempfile, time
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.exceptions import InvalidTag

BW = 125_000
BASE_SF = 8
PRE_UP = 8
THR_UP = 10.0
THR_DN = 20.0
FRAME_LEN = 25
CHANNELS = [903.9e6 + i * 200e3 for i in range(8)]
SNR_LIMIT = {8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0}
MARGIN_DB = 3.0

# ---------------------------------------------------------------- PHY
def gray(n): return n ^ (n >> 1)

def ungray(g):
    n, s = g, g >> 1
    while s:
        n ^= s; s >>= 1
    return n

_ref = {}
def up0(sf):
    if sf not in _ref:
        N = 1 << sf; n = np.arange(N)
        _ref[sf] = np.exp(1j * (np.pi * n * n / N - np.pi * n)).astype(np.complex64)
    return _ref[sf]

def chirp(sf, shift=0, down=False):
    N = 1 << sf; n = np.arange(N)
    c = np.exp(1j * (np.pi * n * n / N + 2 * np.pi * (shift / N - 0.5) * n)).astype(np.complex64)
    return np.conj(c) if down else c

def to_symbols(data, sf):
    bits = np.unpackbits(np.frombuffer(data, np.uint8))
    bits = np.concatenate([bits, np.zeros((-len(bits)) % sf, np.uint8)]).reshape(-1, sf)
    return [gray(int(v)) for v in bits.dot(1 << np.arange(sf - 1, -1, -1))]

def from_symbols(syms, sf, nbytes):
    bits = np.array([[(ungray(int(s)) >> (sf - 1 - i)) & 1 for i in range(sf)] for s in syms], np.uint8).reshape(-1)
    return np.packbits(bits)[:nbytes].tobytes()

def n_symbols(sf): return -(-FRAME_LEN * 8 // sf)

def modulate(frame, sf):
    """8 up-chirps, 2 down-chirps (SFD), 1 header symbol at SF8, payload at `sf`."""
    hdr = gray(((~sf) & 0xF) << 4 | sf)
    parts = [chirp(BASE_SF)] * PRE_UP + [chirp(BASE_SF, down=True)] * 2 + [chirp(BASE_SF, hdr)]
    parts += [chirp(sf, s) for s in to_symbols(frame, sf)]
    return np.concatenate(parts)

def _wrap(v, N): return (v + N / 2) % N - N / 2

def _jac(X, k):
    N = len(X); a, b, c = X[(k - 1) % N], X[k], X[(k + 1) % N]
    den = 2 * b - a - c
    return 0.0 if abs(den) < 1e-12 else float(((a - c) / den).real)

def demod_sym(w, sf):
    return int(np.argmax(np.abs(np.fft.fft(w * np.conj(up0(sf))))))

def _find_preamble(x):
    N = 1 << BASE_SF
    W = sliding_window_view(x, N)[:: N // 2]
    if len(W) < 8: return None
    P = np.abs(np.fft.fft(W * np.conj(up0(BASE_SF)), axis=1)) ** 2
    k = P.argmax(1); pk = P[np.arange(len(P)), k]
    ok = pk / (np.median(P, axis=1) + 1e-30) > THR_UP
    for i in range(len(k) - 6):
        idx = [i, i + 2, i + 4, i + 6]
        if all(ok[j] for j in idx) and all(abs(_wrap(k[idx[m + 1]] - k[idx[m]], N)) <= 1 for m in range(3)):
            return i * (N // 2)
    return None

def noise_floor_snr_db(P, N):
    """Per-sample SNR from one dechirped power spectrum: peak vs median-based noise (median = ln2 * mean)."""
    nb = float(np.median(P)) / math.log(2) + 1e-30
    return 10 * math.log10(max(float(P.max()) - nb, 1e-30) / (N * nb))

def try_decode(x, accept):
    """Pure function over a sample buffer. Returns (status, ...):
    ("none", keep_from) | ("need", keep_from) | ("bad", consume_to) | ("frame", result, consume_to)"""
    N = 1 << BASE_SF; ref = np.conj(up0(BASE_SF)); upn = up0(BASE_SF)
    gu = _find_preamble(x)
    if gu is None: return ("none", max(0, len(x) - 12 * N))
    if gu + 5 * N > len(x): return ("need", gu)
    Xs = [np.fft.fft(x[gu + i * N: gu + (i + 1) * N] * ref) for i in range(1, 5)]
    kk = int(np.argmax(np.abs(Xs[0])))
    ks = [int(np.argmax(np.abs(X))) for X in Xs]
    u = (kk + np.mean([_wrap(ks[i] - kk, N) + _jac(Xs[i], ks[i]) for i in range(4)])) % N
    z = [X[kk] for X in Xs]
    frac = float(np.angle(sum(z[i + 1] * np.conj(z[i]) for i in range(3))) / (2 * np.pi))
    snr_db = float(np.mean([noise_floor_snr_db(np.abs(X) ** 2, N) for X in Xs]))

    dets = []
    for j in range(PRE_UP + 4):
        g = gu + j * N
        if g + N > len(x): return ("need", gu)
        Y = np.fft.fft(x[g: g + N] * upn); P = np.abs(Y) ** 2
        if P.max() / (np.median(P) + 1e-30) > THR_DN:
            dets.append((float(P.max()), g, Y))
    if not dets: return ("bad", gu + (PRE_UP + 2) * N)
    dets.sort(key=lambda d: -d[0])

    for _, g, Y in dets[:3]:
        kd = int(np.argmax(np.abs(Y))); d = (kd + _jac(Y, kd)) % N
        delta0 = _wrap(u + d, N) / 2
        delta = frac + round(delta0 - frac)
        t = int(round((u - delta) % N)) % N
        S = g - t
        if S < 0: continue
        if S + 3 * N > len(x): return ("need", gu)
        n = np.arange(len(x) - S)
        y_h = x[S: S + 3 * N] * np.exp(-2j * np.pi * delta * n[: 3 * N] / N)
        v = ungray(demod_sym(y_h[2 * N: 3 * N], BASE_SF)); lo, hi = v & 0xF, v >> 4
        if hi != ((~lo) & 0xF) or lo not in SNR_LIMIT: continue
        sf = lo; Ns = 1 << sf; ns = n_symbols(sf); L = 3 * N + ns * Ns
        if S + L > len(x): return ("need", gu)
        y = x[S: S + L] * np.exp(-2j * np.pi * delta * n[:L] / N)
        syms = [demod_sym(y[3 * N + i * Ns: 3 * N + (i + 1) * Ns], sf) for i in range(ns)]
        res = accept(from_symbols(syms, sf, FRAME_LEN), {"sf": sf, "snr_db": round(snr_db, 1),
                     "cfo_hz": round(delta * BW / N, 1), "start": int(S)})
        if res is not None: return ("frame", res, S + L)
    return ("bad", gu + (PRE_UP + 3) * N)

def decode_stream(x, accept):
    out, i = [], 0
    while i < len(x):
        r = try_decode(x[i:], accept)
        if r[0] == "frame": out.append(r[1]); i += r[2]
        elif r[0] == "bad": i += r[1]
        else: break
    return out

def recommend_sf(snr_db):
    for sf in sorted(SNR_LIMIT):
        if snr_db >= SNR_LIMIT[sf] + MARGIN_DB: return sf
    return 12

# ---------------------------------------------------------------- MAC / crypto
def load_key(path):
    if os.path.exists(path):
        k = bytes.fromhex(open(path).read().strip())
    else:
        k = os.urandom(32)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f: f.write(k.hex())
        print(f"[key] generated {path} - copy it to the other node over a trusted channel", file=sys.stderr)
    if len(k) != 32: raise ValueError("key must be 32 bytes")
    return k

class Mac:
    """Frame = node(1) | ctr(4) | ChaCha20-Poly1305(payload 4B) + tag 16B = 25 bytes."""
    def __init__(self, key, state_path, node_id):
        self.aead = ChaCha20Poly1305(key); self.node = node_id; self.path = state_path
        self.st = json.load(open(state_path)) if os.path.exists(state_path) else {"tx_ctr": 0, "rx": {}}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f: json.dump(self.st, f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.path)

    @staticmethod
    def _nonce(node, ctr): return bytes([node]) + b"\0\0\0" + ctr.to_bytes(8, "big")

    def seal(self, payload):
        if len(payload) != 4: raise ValueError("payload must be 4 bytes")
        ctr = self.st["tx_ctr"] + 1
        if ctr >= 2 ** 32: raise OverflowError("counter exhausted - rotate key")
        self.st["tx_ctr"] = ctr; self._save()
        aad = bytes([self.node]) + ctr.to_bytes(4, "big")
        return aad + self.aead.encrypt(self._nonce(self.node, ctr), payload, aad)

    def accept(self, frame, meta):
        if len(frame) != FRAME_LEN or frame[0] == self.node: return None
        node, ctr = frame[0], int.from_bytes(frame[1:5], "big")
        try: pt = self.aead.decrypt(self._nonce(node, ctr), frame[5:], frame[:5])
        except InvalidTag: return None
        r = self.st["rx"].setdefault(str(node), {"hi": -1, "bm": 0}); hi, bm = r["hi"], r["bm"]
        if ctr > hi:
            sh = ctr - hi; bm = ((bm << sh) | 1) & (2 ** 64 - 1) if sh < 64 else 1; hi = ctr
        else:
            d = hi - ctr
            if d >= 64 or (bm >> d) & 1: return {"status": "replay", "node": node, "ctr": ctr, **meta}
            bm |= 1 << d
        r["hi"], r["bm"] = hi, bm; self._save()
        return {"status": "ok", "node": node, "ctr": ctr, "payload": pt.hex(),
                "next_sf": recommend_sf(meta["snr_db"]), **meta}

def hop_params(counter, key):
    d = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha256).digest()
    return {"freq_hz": CHANNELS[d[0] % 8], "inverted_iq": bool(d[1] & 1)}

# ---------------------------------------------------------------- sample input
def to_complex(raw, fmt):
    if fmt == "cu8": a = (np.frombuffer(raw[: len(raw) // 2 * 2], np.uint8).astype(np.float32) - 127.5) / 127.5
    elif fmt == "cs8": a = np.frombuffer(raw[: len(raw) // 2 * 2], np.int8).astype(np.float32) / 128
    else: a = np.frombuffer(raw[: len(raw) // 8 * 8], np.float32)
    return (a[0::2] + 1j * a[1::2]).astype(np.complex64)

class Decimator:
    def __init__(self, fs, bw=BW):
        r = fs / bw
        if abs(r - round(r)) > 1e-9: raise ValueError("--fs must be an integer multiple of 125000")
        self.m = int(round(r)); self.n = 0
        if self.m == 1: self.h = None; return
        nt = 16 * self.m + 1; k = np.arange(nt) - (nt - 1) / 2; c = 0.45 / self.m
        h = np.sinc(2 * c * k) * 2 * c * np.hamming(nt); self.h = (h / h.sum()).astype(np.float32)
        self.tail = np.zeros(nt - 1, np.complex64)

    def push(self, x):
        if self.h is None: return x
        y = np.concatenate([self.tail, x]); self.tail = y[-(len(self.h) - 1):]
        f = np.convolve(y, self.h, mode="valid"); out = f[(-self.n) % self.m:: self.m]; self.n += len(f)
        return out.astype(np.complex64)

# ---------------------------------------------------------------- gate + SSE hub
class Gate:
    def __init__(self, ttl=15): self.ttl = ttl; self.until = 0.0
    def open(self): self.until = time.monotonic() + self.ttl
    def is_open(self): return time.monotonic() < self.until

class Hub:
    def __init__(self): self.subs = set(); self.latest = None
    def publish(self, ev):
        self.latest = ev
        for q in list(self.subs):
            try: q.put_nowait(ev)
            except asyncio.QueueFull: pass

async def http_handler(hub, gate, origin, r, w):
    try:
        line = await r.readline()
        while (await r.readline()) not in (b"\r\n", b"\n", b""): pass
        path = line.split()[1].decode() if len(line.split()) > 1 else "/"
        cors = f"Access-Control-Allow-Origin: {origin}\r\n" if origin else ""
        def resp(code, body, ctype="application/json"):
            b = body.encode()
            return (f"HTTP/1.1 {code}\r\nContent-Type: {ctype}\r\nContent-Length: {len(b)}\r\n{cors}\r\n").encode() + b
        if path == "/events":
            w.write(f"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n{cors}\r\n".encode())
            q = asyncio.Queue(64); hub.subs.add(q)
            try:
                while True:
                    w.write(f"data: {json.dumps(await q.get())}\n\n".encode()); await w.drain()
            finally: hub.subs.discard(q)
        elif path == "/latest": w.write(resp("200 OK", json.dumps(hub.latest)))
        elif path == "/gate": w.write(resp("200 OK", json.dumps({"open": gate.is_open()})))
        elif path == "/gated": w.write(resp("200 OK", '{"ok":true}') if gate.is_open() else resp("403 Forbidden", '{"error":"gate closed"}'))
        else: w.write(resp("404 Not Found", "{}"))
        await w.drain()
    except (ConnectionError, asyncio.CancelledError): pass
    finally: w.close()

# ---------------------------------------------------------------- daemon
async def run(args, mac, key):
    hub, gate = Hub(), Gate(args.ttl)
    server = await asyncio.start_server(lambda r, w: http_handler(hub, gate, args.allow_origin, r, w), "127.0.0.1", args.port)
    print(f"[http] 127.0.0.1:{args.port}  /events /latest /gate /gated", file=sys.stderr)
    dec, buf, loop = Decimator(args.fs), np.empty(0, np.complex64), asyncio.get_running_loop()
    src = open(args.file, "rb") if args.file else sys.stdin.buffer
    async with server:
        while True:
            raw = await loop.run_in_executor(None, src.read, args.chunk)
            if not raw: break
            buf = np.concatenate([buf, dec.push(to_complex(raw, args.fmt))])
            while True:
                r = try_decode(buf, mac.accept)
                if r[0] == "frame":
                    ev = {**r[1], "t": time.time()}
                    if ev["status"] == "ok" and bytes.fromhex(ev["payload"])[0] == 1:
                        gate.open(); ev["gate_open_s"] = args.ttl
                        if args.intent and os.path.exists("/system/bin/am"):
                            os.system(f"am start -a android.intent.action.VIEW -d '{args.intent}' >/dev/null 2>&1")
                    hub.publish(ev); print(json.dumps(ev), flush=True); buf = buf[r[2]:]
                elif r[0] == "bad": buf = buf[r[1]:]
                else: buf = buf[r[1]:]; break
        if args.file: await asyncio.sleep(0.2)

def emit(path, payload_hex, sf, mac):
    from scipy.signal import resample_poly
    sig = modulate(mac.seal(bytes.fromhex(payload_hex)), sf)
    sig = np.concatenate([np.zeros(2000, np.complex64), sig, np.zeros(2000, np.complex64)])
    up = resample_poly(sig, 8, 1); up = up / np.abs(up).max() * 100
    iq = np.empty(2 * len(up), np.int8); iq[0::2] = np.round(up.real); iq[1::2] = np.round(up.imag)
    iq.tofile(path)
    print(f"wrote {path}: transmit with hackrf_transfer -t {path} -f <Hz> -s 1000000 (1 Msps). Stay within your region's ISM limits.")

# ---------------------------------------------------------------- self-test
def selftest():
    rng = np.random.default_rng(7); d = tempfile.mkdtemp(); key = os.urandom(32)
    def mk(): return Mac(key, os.path.join(d, f"{rng.integers(1e9)}.json"), 1), Mac(key, os.path.join(d, f"{rng.integers(1e9)}.json"), 2)
    def channel(sig, snr_db, cfo_bins):
        lead, trail = int(rng.integers(300, 3000)), 3000; L = lead + len(sig) + trail
        s2 = 10 ** (-snr_db / 10)
        x = (rng.standard_normal(L) + 1j * rng.standard_normal(L)) * math.sqrt(s2 / 2)
        n = np.arange(len(sig)); x[lead: lead + len(sig)] += sig * np.exp(2j * np.pi * (cfo_bins / 256 * n + rng.random()))
        return x.astype(np.complex64)
    print("PER vs per-sample SNR (40 frames each, random timing offset and +/-30-bin CFO)")
    for sf in (8, 10):
        row = []
        for snr in (0, -6, -10, -12):
            tx, rx = mk(); ok = 0
            for _ in range(40):
                pl = bytes([1]) + bytes(rng.integers(0, 256, 3, dtype=np.uint8))
                x = channel(modulate(tx.seal(pl), sf), snr, rng.uniform(-30, 30))
                res = decode_stream(x, rx.accept)
                ok += bool(res) and res[0]["status"] == "ok" and res[0]["payload"] == pl.hex()
            row.append(f"{snr:+d} dB: {ok}/40")
        print(f"  SF{sf}: " + " | ".join(row))
    tx, rx = mk(); pl = bytes([1, 2, 3, 4]); fr = tx.seal(pl); sig = modulate(fr, 9)
    a = decode_stream(channel(sig, 0, 5.3), rx.accept)
    b = decode_stream(channel(sig, 0, -9.1), rx.accept)
    print("  replay of same frame:", a[0]["status"], "->", b[0]["status"])
    bad = bytearray(fr); bad[6] ^= 0x40
    c = decode_stream(channel(modulate(bytes(bad), 8), 0, 0), rx.accept)
    print("  tampered frame accepted:", bool(c))
    wrong = Mac(os.urandom(32), os.path.join(d, "w.json"), 2)
    print("  wrong key accepted:", bool(decode_stream(channel(modulate(tx.seal(pl), 8), 0, 0), wrong.accept)))
    x = channel(modulate(tx.seal(pl), 8), 0, 3); x = np.concatenate([x, x])
    print("  two bursts in one buffer decoded:", len(decode_stream(x, rx.accept)))
    print("  SF recommendation for SNR -2/-11/-17 dB:", [recommend_sf(v) for v in (-2, -11, -17)])

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--fmt", choices=["cu8", "cs8", "cf32"], default="cu8")
    p.add_argument("--fs", type=int, default=250000); p.add_argument("--file")
    p.add_argument("--chunk", type=int, default=1 << 16); p.add_argument("--port", type=int, default=8765)
    p.add_argument("--node", type=int, default=2); p.add_argument("--key", default="lweb.key")
    p.add_argument("--state", default="lweb_state.json"); p.add_argument("--ttl", type=int, default=15)
    p.add_argument("--allow-origin", default=""); p.add_argument("--intent", default="")
    p.add_argument("--emit"); p.add_argument("--payload", default="01000000"); p.add_argument("--sf", type=int, default=8)
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest: return selftest()
    mac = Mac(load_key(a.key), a.state, a.node)
    if a.emit: return emit(a.emit, a.payload, a.sf, mac)
    asyncio.run(run(a, mac, None))

if __name__ == "__main__":
    main()