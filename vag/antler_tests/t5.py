import sys, ctypes
sys.path[:0] = ['/home/claude/vagemu/fastcore', '/home/claude/vagemu', '/home/claude/fastread']
from emu_kline_fast import FastECU
from me75fast import F
import ramhandler2 as RH
flash = open(sys.argv[1], 'rb').read(); baud = int(sys.argv[2])
blob = RH.build(0x385000, RH.TABLE_360101)[0]
e = FastECU(flash); k = e.client(log=lambda *a: None); k.connect(0x11, 'slow'); k.start_session(0x86, baud=baud); k.timing_fast()
for i in range(0, len(blob), 0x40): k.write_memory(0x385000 + i, blob[i:i + 0x40])
k.write_memory(0xE228, bytes.fromhex('0010e100'))
L = e.L; L.cpu_wdt_stats.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint64), ctypes.c_int]; ws = (ctypes.c_uint64 * 3)()
def wdt(): L.cpu_wdt_stats(e.h, ws, 1); return ws[0] / F * 1000
def frame(b):
    if len(b) < 3: return None, None, b
    if b[0] == 0: n = b[1]; total = 3 + n; p = b[2:2 + n]
    else: n = b[0] & 0x3F; total = 2 + n; p = b[1:1 + n]
    return p, (sum(b[:total - 1]) & 0xFF) == b[total - 1] if len(b) >= total else False, b[total:]
def req(payload, wait_ms=40):
    f = bytes([len(payload)]) + payload; f += bytes([sum(f) & 0xFF])
    e.rx.clear(); t0 = e.now(); e.tester_send(f, baud)
    # run until a whole answer frame has come (or wait_ms), then note when the ECU listens again (state 0x22)
    got = b''; t_end = None
    while e.now() - t0 < wait_ms / 1000:
        e.run_until(e.now() + 0.0002)
        got = bytes(b for _, b, bd in e.rx if abs(bd - baud) / baud < 0.04)[len(f):]
        p, ok, rest = frame(got)
        if p is not None and ok is not None and (ok or len(got) > 300): t_end = e.now(); break
    t_ready = None
    while e.now() - t0 < 0.2:
        if e.e.cpu.iram[0xE07C] == 0x22: t_ready = e.now(); break
        e.run_until(e.now() + 0.0002)
    return got, t0, t_end, t_ready
srst0 = e.srst()[1]; wdt()
good = 0; times = []; gaps = []
for i in range(12):
    a = 0x800000 + i * 0xFB; n = 0xFB if i else 0x10
    got, t0, t_end, t_ready = req(bytes([0xBD, a >> 16, (a >> 8) & 0xFF, a & 0xFF, n]))
    p, ok, rest = frame(got)
    match = p is not None and p[1:] == flash[a - 0x800000:a - 0x800000 + n]
    good += bool(match and ok and not rest)
    if t_end: times.append((t_end - t0) * 1000)
    if t_end and t_ready: gaps.append((t_ready - t_end) * 1000)
    if not (match and ok and not rest) and i < 3:
        print('block', i, 'got', len(got), 'bytes, head', got[:12].hex(' '), '... tail', got[-6:].hex(' '))
        ref = flash[a - 0x800000:a - 0x800000 + n]
        body = got[3:3 + n]
        diff = [j for j in range(min(len(body), n)) if body[j] != ref[j]]
        print('   first data diff at', diff[:5], 'of', len(diff))
print(baud, good, '/12 blocks right; request->frame end', [round(x,1) for x in times], 'frame end->listening', [round(x,1) for x in gaps])
p, ok, rest = frame(req(bytes([0xBD, 0x80, 0, 0, 0xFC]))[0]); print('n=0xFD ->', p.hex() if p else p, '(expect 7f bd 12)')
print('then BC:', frame(req(bytes([0xBC, 0x80, 0, 0, 8]))[0])[0], '| RMBA:', frame(req(bytes([0x23, 0x38, 0, 0, 4]))[0])[0], '| 3E:', frame(req(b'\x3e')[0])[0])
print('software resets during test: %d; longest watchdog gap %.1f ms; S0TIC %04X S0RIC %04X S0CON %04X PECC7 %04X E074 %04X E07C %02X' %
      (e.srst()[1] - srst0, wdt(), e.w(0xFF6C), e.w(0xFF6E), e.w(0xFFB0), e.w(0xFECE), e.w(0xE074), e.e.cpu.iram[0xE07C]))
