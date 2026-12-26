"""Live FKKVS on every 50-series build, end to end on the emulated car (v3 patcher).

For each bin: patch it with Live Tuning\\live_patch.py, run the virtual car with the engine model,
and drive the live table over the cable the way Antler does (D2 0xBA 2-byte writes, 0xBB reads):
  1  switch word 0000 at key-on, RAM block empty
  2  load: switch off, axes + cells, header LAST, read back equal
  3  switch on, unedited table: FKKVS equal to the flash table
  4  the cell under the operating point +10 %: FKKVS rises
  5  a far cell: no change at this point
  6  cells put back: FKKVS back
  7  switch cleared with the edit still in RAM: flash table
  8  switch on with the header wiped: flash table (guard)
  9  soak with the switch on: RAM block unchanged by the ECU, FKKVS steady
 10  no ECU resets
Also reports which cell order the lookup uses (A: cell[rpm*16+te], B: the same, checked).

    python live/live_all_test.py <bin> [<bin> ...]
"""
import sys, os, struct, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'car')); sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
from carsim import Car, R
from engine import Engine
from live_d2_test import D2 as _D2

ANSWER_IDS = (0x01200021, 0x01000021)      # 2005+ ECM answers on 0x01200021, 2003-04 on 0x01000021


class D2(_D2):
    hook = None
    skip = 5           # FB a2 a1 a0 n data on 2005+ code; 2003-04 code leaves out n (set to 4)
    def read(self, addr, n):
        a = [(addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]
        ans = self.request([0xBB] + a + [n], 0xFB)
        if not ans: return None
        body = b''
        for fr in ans:                                   # frame header: low 3 bits / count = bytes used
            h = fr[0]; cnt = (h & 7) if (h & 0x80 or h & 0x40) else 7
            body += fr[1:1 + cnt]
        k = body.find(bytes([0xFB]))
        return body[k + self.skip:k + self.skip + n] if k >= 0 else None
    def tick(self, n=1):
        for _ in range(n):
            _D2.tick(self, 1)
            if self.hook and self.n % 10 == 0: self.hook(self.c)
    def request(self, payload, answer_sid, timeout_ms=300):
        from live_d2_test import frames
        self.answers()
        for fr in frames(payload):
            self.send(fr); self.tick(getattr(self, 'GAP', 3))
        t0 = self.e.states; lim = timeout_ms / 1000 * self.e.clock_hz(); got = []
        while self.e.states - t0 < lim:
            self.tick()
            for t, i, d in self.answers():
                if i not in ANSWER_IDS: continue
                got.append(bytes(d))
                if d[0] & 0x40: return got
        return got

_lp = os.environ.get('LIVE_PATCH', os.path.join(ROOT, '..', 'Live Tuning', 'live_patch.py'))
spec = importlib.util.spec_from_file_location('live_patch', _lp); L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)

FLAG, RAMTAB = L.SWITCH, L.RAMBLK


def run(path):
    raw = open(path, 'rb').read()
    P = L.find(raw)
    f = raw if L.state(raw, P) == 'live' else L.patch(raw, P)
    blk = f[P['block']:P['block'] + P['blen']]
    co, ro, to, rw = P['cells_off'], P['rpm_off'], P['te_off'], P['rpm_w']
    xa = [blk[ro + i] for i in range(16)] if rw == 1 else list(struct.unpack_from('<16H', blk, ro))
    ya = list(struct.unpack_from('<16H', blk, to))
    print('\n== %s  [%s, family %s, block %05X, hook %05X -> cave %05X]' % (os.path.basename(path), P['build'], P['family'], P['block'], P['hook'], P['cave']))
    c = Car(f); eng0 = Engine(c)
    if P['family'] == 'B':
        # Bench limit on 2003-04 code: the emulated start never sets the ECU's 'engine running' bit
        # FD82.9 nor FD44.12, so the FKKVS routine (0x82ED0 / 0x82CA6) is skipped and te stays 0.
        # Hold both, as the real engine does once started, so the lookup runs with real inputs.
        # The running bit is the JNB just before the te load of the FKKVS routine (QK FD82.9, QH FD82.8).
        k = f.rfind(b'\x9a', P['hook'] - 0x60, P['hook'] - 0x30)
        boff, bit = 0xFD00 + 2 * f[k + 1], f[k + 3] >> 4
        print('bench: holding %04X.%d and FD44.12 set' % (boff, bit))
        def eng(car):
            eng0(car); e = car.e
            e.cpu.L.cpu_write16(e.cpu.h, boff, R(e, boff) | (1 << bit))
            e.cpu.L.cpu_write16(e.cpu.h, 0xFD44, R(e, 0xFD44) | 0x1000)
    else:
        eng = eng0
    c.start(900, hook=eng); c.run(6_000_000, hook=eng)
    c.set_pedal(0.25); c.e.crank(2500, cc=(15,), bits=(15,)); c.run(8_000_000, hook=eng)
    t = D2(c, log=lambda *a: None); t.hook = eng
    if P['family'] == 'B': t.skip = 4
    rpm_rd = (lambda: c.e.cpu.phys_read8(P['rpm_in']))

    def fk(n=12):
        vals = []
        for _ in range(n):
            t.tick(150); vals.append(R(c.e, P['fk_out']))
        return sum(vals) / len(vals), rpm_rd(), R(c.e, P['te_in'])

    res = []
    def check(name, ok, info=''):
        res.append(ok); print('%-4s %-56s %s' % ('OK' if ok else 'FAIL', name, info))

    base, nb, te = fk()
    print('operating point: rpm byte %d (%d rpm), te %d (%.2f ms), FKKVS %.0f (flash)' % (nb, nb * 40, te, te * 0.0032, base))
    check('FKKVS output is live (not 0)', base > 1000, '%.0f' % base)
    sw0 = t.read(FLAG, 2)
    empty = t.read(RAMTAB, 8)
    check('switch 0000 and RAM block empty at key-on', sw0 == b'\x00\x00' and empty == bytes(8),
          (sw0.hex() if sw0 else '-') + ' / ' + (empty.hex() if empty else '-'))

    t.write(FLAG, b'\x00\x00')
    ok = True
    for i in range(P['hlen'], P['blen'], 2):
        ok = ok and t.write(RAMTAB + i, blk[i:i + 2])
    ok = ok and t.write(RAMTAB, blk[:P['hlen']])
    back = b''.join(t.read(RAMTAB + i, 32) or b'' for i in range(0, P['blen'], 32))[:P['blen']]
    check('load: %d bytes, header last, read back identical' % P['blen'], ok and back == blk, '%d bytes' % len(back))
    t.write(FLAG, b'\x5A\xA5')
    sw = t.read(FLAG, 2)
    on, _, _ = fk()
    t.write(FLAG, b'\x00\x00'); fl, _, _ = fk(); t.write(FLAG, b'\x5A\xA5')
    check('switch on, unedited RAM table = flash', sw == b'\x5A\xA5' and abs(on - fl) <= 0.02 * fl, 'RAM %.0f, flash %.0f' % (on, fl))
    base, nb, te = fk()

    xi = min(range(16), key=lambda i: abs(xa[i] - nb)); yi = min(range(16), key=lambda j: abs(ya[j] - te))
    order = None
    for name, idx in (('rpm-major cell[rpm*16+te]', xi * 16 + yi), ('te-major cell[te*16+rpm]', yi * 16 + xi)):
        a = RAMTAB + co + 2 * idx
        old = struct.unpack_from('<H', blk, co + 2 * idx)[0]
        t.write(a, struct.pack('<H', min(0xFFFF, int(old * 1.10))))
        up, _, _ = fk()
        if up > base * 1.02:
            order = (name, idx, a, old, up); break
        t.write(a, struct.pack('<H', old)); fk(4)
    check('cell under the operating point +10 %: FKKVS rises', order is not None,
          ('%s, %.0f -> %.0f (%+.1f %%)' % (order[0], base, order[4], 100 * (order[4] - base) / base)) if order else 'no cell moved it')
    if order:
        name, idx, a, old, up = order
        P['order'] = name
        fx, fy = (idx // 16, idx % 16)
        far_idx = ((fx + 8) % 16) * 16 + (fy + 8) % 16
        far = RAMTAB + co + 2 * far_idx
        t.write(far, b'\xFF\x7F'); same, _, _ = fk()
        check('far cell: no change here', abs(same - up) <= 0.01 * up, '%.0f' % same)
        t.write(a, struct.pack('<H', old)); t.write(far, blk[co + 2 * far_idx:co + 2 * far_idx + 2])
        rev, _, _ = fk()
        check('cells put back: FKKVS back', abs(rev - base) <= 0.015 * base, '%.0f' % rev)
        t.write(a, struct.pack('<H', min(0xFFFF, int(old * 1.10)))); ed, _, _ = fk()
        t.write(FLAG, b'\x00\x00'); off, _, _ = fk()
        check('switch cleared, edit still in RAM: flash table', off < ed * 0.98 and abs(off - rev) <= 0.015 * rev, 'edited %.0f -> %.0f' % (ed, off))
        t.write(a, struct.pack('<H', old))
    t.write(RAMTAB, bytes(P['hlen'])); t.write(FLAG, b'\x5A\xA5')
    g, _, _ = fk()
    check('switch on, header wiped: flash table (guard)', abs(g - fl) <= 0.03 * fl, '%.0f (flash %.0f)' % (g, fl))
    # soak: proper table, switch on, engine through a few operating points
    t.write(FLAG, b'\x00\x00'); t.write(RAMTAB, blk[:P['hlen']]); t.write(FLAG, b'\x5A\xA5')
    for rpm, ped in ((900, 0.0), (3200, 0.45), (5200, 0.9), (1800, 0.15)):
        c.set_pedal(ped); c.e.crank(rpm, cc=(15,), bits=(15,)); c.run(6_000_000, hook=eng)
    back = b''.join(t.read(RAMTAB + i, 32) or b'' for i in range(0, P['blen'], 32))[:P['blen']]
    v, _, _ = fk()
    check('soak, switch on: RAM block untouched by the ECU', back == blk, 'FKKVS %.0f at the end' % v)
    t.write(FLAG, b'\x00\x00')
    rs = sorted(set('%05X' % a for a, _, _ in c.e.srst_reasons()))
    check('no ECU resets', not t.resets and not rs, ','.join(rs))
    print('%d of %d checks passed' % (sum(res), len(res)))
    return all(res), P


if __name__ == '__main__':
    allok = True; summary = []
    for p in sys.argv[1:]:
        try:
            ok, P = run(p)
        except Exception as e:
            import traceback; traceback.print_exc(); ok, P = False, {'build': '?'}
        allok &= ok; summary.append((os.path.basename(p), P.get('build'), P.get('order'), ok))
    print('\nSUMMARY')
    for s in summary: print('  %-40s %-12s %-28s %s' % (s[0][:40], s[1], s[2], 'PASS' if s[3] else 'FAIL'))
    sys.exit(0 if allok else 1)
