from model import *
import pickle, random
L = None
def ramblk(e): return bytes(e.cpu.phys_read8(RAMTAB + k) for k in range(580))
def load(e, blk):
    for k in range(0, 580, 2): e.cpu.phys_write16(RAMTAB + k, struct.unpack_from('<H', blk, k)[0])
def cap(e, n, log, before=None, after=None):
    Lb, h = e.cpu.L, e.cpu.h; end = e.cpu.icount + n
    while e.cpu.icount < end:
        Lb.cpu_set_bp(h, CALL)
        if e.run(end - e.cpu.icount) != 3: break
        x, y = e.cpu.R(14), e.cpu.R(15)
        if before: before(e)
        live = e.cpu.phys_read16(FLAG) == 0xA55A
        snap = ramblk(e) if live else None
        Lb.cpu_set_bp(h, RET); rc = e.run(1 << 20)
        log.append((x, y, e.cpu.R(4), live, snap, rc))
        if after: after(e)
    Lb.cpu_set_bp(h, 0xFFFFFFFF)
def go(e, before=None, after=None, pts=PTS):
    log = []
    for rpm, maf, tps in pts:
        e.crank(rpm, cc=(15,), bits=(15,)); e.adc(0, maf); e.adc(1, tps); e.adc(3, 0x3FF - tps)
        cap(e, 1_500_000, log, before, after)
    return log

f = open(LIVE, 'rb').read(); stock = f[TAB:TAB + 580]
xa, ya, c = table(stock); nx, ny = len(xa), len(ya)

# A: identity — same inputs give same output, stock flash vs live RAM copy
ref = {}
for x, y, p, r, _ in pickle.load(open('/tmp/t2.pkl', 'rb'))['stock']: ref.setdefault((x, y), set()).add(r)
on = pickle.load(open('/tmp/t2.pkl', 'rb'))['shim_on']
shared = [(x, y, r) for x, y, p, r, _ in on if (x, y) in ref]
print('A identity: shared operating points', len(shared), 'mismatches', sum(r not in ref[(x, y)] for x, y, r in shared))

# B: edit one cell +10 % (rpm idx 6 = 63*40=2520 rpm, te idx 9 = 1875)
_, e = boot(LIVE); load(e, stock); e.cpu.phys_write16(FLAG, 0xA55A)
ed = bytearray(stock); I, J = 6, 9; off = 4 + 2 * nx + 2 * ny + 2 * (I * ny + J)
old = struct.unpack_from('<H', ed, off)[0]; struct.pack_into('<H', ed, off, min(0xFFFF, int(old * 1.10)))
e.run(2_000_000); load(e, bytes(ed))
log = go(e)
chg = [(x, y, r, interp(stock, x, y), interp(bytes(ed), x, y)) for x, y, r, *_ in log]
inside = [t for t in chg if xa[I - 1] < t[0] < xa[I + 1] and ya[J - 1] < t[1] < ya[J + 1]]
outside = [t for t in chg if t not in inside]
print('B edit cell (%d rpm, te %d) %d -> %d' % (xa[I] * 40, ya[J], old, struct.unpack_from('<H', ed, off)[0]))
print('   lookups inside the cell support', len(inside), 'max|ecu-edited model|', max([abs(t[2] - t[4]) for t in inside] or [0]),
      'max change vs stock', max([t[2] - t[3] for t in inside] or [0]))
print('   lookups outside', len(outside), 'max|ecu-stock model|', max(abs(t[2] - t[3]) for t in outside), 'resets', e.srst_reasons())

# C: torn byte-by-byte writes while running: a whole-map +15 % rewrite, one BYTE per lookup
_, e = boot(LIVE); load(e, stock); e.cpu.phys_write16(FLAG, 0xA55A)
tgt = bytearray(stock)
for k in range(nx * ny):
    o = 4 + 2 * nx + 2 * ny + 2 * k; struct.pack_into('<H', tgt, o, min(0xFFFF, int(struct.unpack_from('<H', tgt, o)[0] * 1.15)))
order = list(range(4 + 2 * nx + 2 * ny, 580)); random.seed(1); random.shuffle(order); q = iter(order)
def wbyte(e):
    k = next(q, None)
    if k is not None: e.cpu.phys_write8(RAMTAB + k, tgt[k])
log = go(e, before=wbyte)
err = [abs(interp(s, x, y) - r) for x, y, r, live, s, rc in log]
torn = []
for x, y, r, live, s, rc in log:
    lo, hi = sorted((interp(stock, x, y), interp(bytes(tgt), x, y)))
    if not (lo - 2 <= r <= hi + 2): torn.append(r - interp(bytes(tgt), x, y))
print('C torn writes: lookups', len(log), 'ECU == model(RAM at that instant) max err', max(err),
      '| outside old..new range:', len(torn), 'worst', max(map(abs, torn)) if torn else 0, 'resets', e.srst_reasons())

# D: canary — does the ECU itself ever write 0x308004..0x308263 ?
_, e = boot(LIVE); pat = bytes((i * 37 + 11) & 0xFF for i in range(0x260))
for k in range(0x260): e.cpu.phys_write8(0x308004 + k, pat[k])
e.cpu.phys_write16(FLAG, 0)
go(e); after = bytes(e.cpu.phys_read8(0x308004 + k) for k in range(0x260))
print('D canary: bytes changed by ECU', sum(a != b for a, b in zip(pat, after)), [hex(0x308004 + k) for k in range(0x260) if pat[k] != after[k]][:8])

# E: flag on with an EMPTY / garbage block (the dangerous case)
for nm, blk in (('zeros', bytes(580)), ('ff', b'\xff' * 580)):
    _, e = boot(LIVE); load(e, blk); e.cpu.phys_write16(FLAG, 0xA55A)
    log = go(e, pts=PTS[::4])
    print('E flag on, block=%s: lookups' % nm, len(log), 'outputs', sorted({r for x, y, r, *_ in log})[:6], 'resets', e.srst_reasons(),
          'stuck', sum(rc != 3 for *_, rc in log))

# F: flip flag on/off every lookup
_, e = boot(LIVE); load(e, bytes(tgt))
def flip(e): e.cpu.phys_write16(FLAG, 0 if e.cpu.phys_read16(FLAG) == 0xA55A else 0xA55A)
log = go(e, before=flip)
bad = sum(abs(r - interp(bytes(tgt) if live else stock, x, y)) > 2 for x, y, r, live, s, rc in log)
print('F flag toggled every lookup: lookups', len(log), 'wrong-source results', bad, 'resets', e.srst_reasons())
