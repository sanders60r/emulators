"""Live FKKVS editing over the cable, end to end, on the emulated car.

The virtual car runs a 50GPHJ live-FKKVS bin (addresses below are 50GPHJ's) with the engine model,
and a virtual tester sends the same D2 frames Antler sends (0xBA write / 0xBB read, framing as in
Antler's D2Message.cpp) while the engine runs. Checks: the block lands in RAM byte for byte, the
ECU's FKKVS output (0x30297C) follows the RAM table once the switch is set, a one-cell edit moves
it and only near that cell, and clearing the switch brings back the flashed table.

    python live/live_d2_test.py <50GPHJ live bin>
"""
import sys, os, struct
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'car')); sys.path.insert(0, ROOT)
from carsim import Car, R
from engine import Engine
from tester import Tester, ECM

if len(sys.argv) < 2: sys.exit(__doc__)
BIN = sys.argv[1]
TAB, RAMTAB, FLAG, OUT = 0x23558, 0x308010, 0x308008, 0x30297C
NMOT_B, TE = 0xF40E, 0x302982


def frames(payload):
    """Antler's generateCanFrames: [ecu] + payload, 7 bytes per frame, prefix 8|first|last|count."""
    data = [ECM] + list(payload); out = []; ser = 0
    for i in range(0, len(data), 7):
        n = min(7, len(data) - i); first = i == 0; last = i + n >= len(data)
        pre = 8 + (0x80 if first else 0) + (0x40 if last else ser) + (n if first or last else 0)
        out.append([pre] + data[i:i + n]); ser = (ser + 1) % 8
    return out


class D2(Tester):
    def request(self, payload, answer_sid, timeout_ms=300):
        self.answers()
        for fr in frames(payload):
            self.send(fr); self.tick(getattr(self,'GAP',3))
        t0 = self.e.states; lim = timeout_ms / 1000 * self.e.clock_hz(); got = []
        while self.e.states - t0 < lim:
            self.tick()
            for t, i, d in self.answers():
                if i != 0x01200021: continue
                got.append(bytes(d))
                if d[0] & 0x40: return got          # last frame of the answer
        return got

    def write(self, addr, data):
        """0xBA in single frames of at most 2 bytes (one aligned word = one cell, never torn).
        Longer 0xBA requests span CAN frames; the emulated ECU only took those with ~10 ms
        between frames, so the test does not rely on them."""
        ok = True
        for i in range(0, len(data), 2):
            a_ = addr + i
            a = [(a_ >> 16) & 0xFF, (a_ >> 8) & 0xFF, a_ & 0xFF]
            ans = self.request([0xBA] + a + list(data[i:i + 2]), 0xFA)
            ok = ok and bool(ans) and ans[0][2] == 0xFA
        return ok

    def read(self, addr, n):
        a = [(addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]
        ans = self.request([0xBB] + a + [n], 0xFB)
        if not ans: return None
        body = b''.join(fr[1:] for fr in ans)       # strip the prefix byte of each frame
        k = body.find(bytes([0xFB]))
        return body[k + 5:k + 5 + n] if k >= 0 else None   # FB a2 a1 a0 n data


def main():
    f = open(BIN, 'rb').read()
    stock = f[TAB:TAB + 580]
    nx, ny = struct.unpack_from('<HH', stock)
    xa = struct.unpack_from('<16H', stock, 4); ya = struct.unpack_from('<16H', stock, 36)
    c = Car(f); eng = Engine(c)
    print('bin', os.path.basename(BIN), 'table %dx%d' % (nx, ny))
    c.start(900, hook=eng); c.run(6_000_000, hook=eng)
    c.set_pedal(0.25); c.e.crank(2500, cc=(15,), bits=(15,)); c.run(8_000_000, hook=eng)
    t = D2(c, log=lambda *a: None)

    def fk(n=12):
        vals = []
        for _ in range(n):
            t.tick(150); vals.append(R(c.e, OUT))
        return sum(vals) / len(vals), c.e.cpu.phys_read8(NMOT_B), R(c.e, TE)

    res = []
    def check(name, ok, info=''):
        res.append(ok); print('%-4s %-52s %s' % ('OK' if ok else 'FAIL', name, info))

    base, nb, te = fk()
    print('operating point: rpm byte %d (%d rpm), te %d, FKKVS %.0f (flash, switch off)' % (nb, nb * 40, te, base))
    sw0 = t.read(FLAG, 2)
    check('switch word reads 0000 at key-on', sw0 == b'\x00\x00', sw0.hex() if sw0 else 'no answer')

    # Load: clear switch, axes + cells, header last, then the switch
    t.write(FLAG, b'\x00\x00')
    body = stock[4:]
    for i in range(0, len(body), 16):
        a = t.write(RAMTAB + 4 + i, body[i:i + 16])
        if not a: check('0xBA write accepted at %06X' % (RAMTAB + 4 + i), False); break
    t.write(RAMTAB, stock[:4])
    back = b''.join(t.read(RAMTAB + i, 32) or b'' for i in range(0, 580, 32))[:580]
    check('580-byte block reads back identical', back == stock, '%d bytes' % len(back))
    t.write(FLAG, b'\x5A\xA5')
    sw = t.read(FLAG, 2)
    check('switch word reads A55A', sw == b'\x5A\xA5', sw.hex() if sw else '')
    on, _, _ = fk()
    t.write(FLAG, b'\x00\x00'); fl, _, _ = fk(); t.write(FLAG, b'\x5A\xA5')
    check('RAM table, unedited: FKKVS same as flash', abs(on - fl) <= 0.02 * fl, 'RAM %.0f, flash %.0f' % (on, fl))
    base, nb, te = fk()

    # Edit the cell under the operating point, +10 %, one aligned 2-byte write
    xi = max(i for i in range(16) if xa[i] <= nb or i == 0)
    yi = max(j for j in range(16) if ya[j] <= te or j == 0)
    if xi < 15 and nb - xa[xi] > xa[xi + 1] - nb: xi += 1
    if yi < 15 and te - ya[yi] > ya[yi + 1] - te: yi += 1
    cell = RAMTAB + 68 + 2 * (xi * 16 + yi)
    old = struct.unpack_from('<H', stock, 68 + 2 * (xi * 16 + yi))[0]
    new = min(0xFFFF, int(old * 1.10))
    t.write(cell, struct.pack('<H', new))
    up, _, _ = fk()
    check('cell +10 %% (rpm %d, te %d): FKKVS rises' % (xa[xi] * 40, ya[yi]), up > base * 1.02,
          '%.0f -> %.0f (%+.1f %%)' % (base, up, 100 * (up - base) / base))
    # Far cell edit: no effect here
    far = RAMTAB + 68 + 2 * (((xi + 8) % 16) * 16 + (yi + 8) % 16)
    t.write(far, b'\xFF\x7F')
    same, _, _ = fk()
    check('edit of a far cell leaves this point alone', abs(same - up) <= 0.01 * up, '%.0f' % same)
    # Back to stock values in RAM
    t.write(cell, struct.pack('<H', old)); t.write(far, stock[far - RAMTAB:far - RAMTAB + 2])
    rev, _, _ = fk()
    check('cells restored: FKKVS back', abs(rev - base) <= 0.01 * base, '%.0f' % rev)
    # Switch off with an edited table in RAM: flash again
    t.write(cell, struct.pack('<H', new)); ed, _, _ = fk()
    t.write(FLAG, b'\x00\x00')
    off, _, _ = fk()
    check('switch cleared (edit still in RAM): flash table', off < ed * 0.98 and abs(off - rev) <= 0.01 * rev,
          'edited %.0f -> %.0f' % (ed, off))
    # v2 guard: switch on, header wiped -> flash table
    t.write(RAMTAB, b'\x00\x00\x00\x00'); t.write(FLAG, b'\x5A\xA5')
    g, _, _ = fk()
    check('switch on, header wiped: flash table (v2 guard)', abs(g - off) <= 0.01 * off, '%.0f' % g)
    t.write(FLAG, b'\x00\x00')
    rs = sorted(set('%05X' % a for a, _, _ in c.e.srst_reasons()))
    check('no ECU resets during the test', not t.resets and not rs, ','.join(rs))
    print('\n%d of %d checks passed' % (sum(res), len(res)))
    return 0 if all(res) else 1


if __name__ == '__main__':
    sys.exit(main())
