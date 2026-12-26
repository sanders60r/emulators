"""sd20f_cave_test.py: the 20FWHJ SD cave (Speed Density\\source\\sd_me70_build.py) on the C167 core against its
specification, case by case. python car/sd20f_cave_test.py [stock.bin]
Spec (v6.3 on 20FWHJ): u outside lo..hi -> full scale; else sat(u*G/512) + O clamped to 0..FFFF (overflow -> full
scale); capped at pvdkds + margin; minus ofs (0x300E26) floored at 0; state = (old + s) / 2 in 17 bits;
step = state - old; PS_W = state + ofs saturated; return to 0x0497D6; only R12-R14, MDH/MDL and the three words change."""
import os, sys, struct, random, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..'))
import c167, c167_exec  # noqa
from c167 import C167
spec = importlib.util.spec_from_file_location('sdb', r'D:\Foundation\Speed Density\source\sd_me70_build.py')
SDB = importlib.util.module_from_spec(spec); spec.loader.exec_module(SDB)
import me70

def ref(u, old, pv, ofs, G, O, lo=41, hi=982, mg=1600):
    full = 0xFFFF
    if u < lo or u > hi: s = full
    else:
        p = ((u << 5) & 0xFFFF) * G; mdh, mdl = p >> 16, p & 0xFFFF
        x = full if (mdh & 0x8000 or (mdh << 2) > 0xFFFF) else ((mdh << 2) | (mdl >> 14)) & 0xFFFF
        v = x + O
        s = full if v > 0xFFFF else max(0, v)
    cap = min(0xFFFF, pv + mg); s = min(s, cap); s = max(0, s - ofs)
    new = (s + old) >> 1; step = (new - old) & 0xFFFF
    return new, step, min(0xFFFF, new + ofs)

def run(cpu, u, old, pv, ofs):
    for a, v in ((0x3001EC, u), (0x30111C, old), (0x3022EA, pv), (0x300E26, ofs), (0x301118, 0x5A5A), (0xF82A, 0xA5A5)):
        cpu.phys_write16(a, v)
    for r in range(16): cpu.setR(r, 0x1000 + r)
    cpu._w16i(0xFE08, 0x0F); cpu.ip = 0x4000; cpu._w16i(0xFF10, 0)
    n = 0
    while cpu.code_phys() != 0x497D6:
        cpu.step(); n += 1
        assert n < 200, 'runaway at %06X' % cpu.code_phys()
    regs = [cpu.R(r) for r in range(16)]
    bad = [r for r in range(16) if r not in (12, 13, 14) and regs[r] != 0x1000 + r]
    return cpu.phys_read16(0x30111C), cpu.phys_read16(0x301118), cpu.phys_read16(0xF82A), n, bad

if __name__ == '__main__':
    src = open(sys.argv[1], 'rb').read() if len(sys.argv) > 1 else me70.t5()
    rnd = random.Random(7); tot = bad = 0; nmax = 0
    pairs = [('stock', None, None), ('3bar', None, None), ('4bar', None, None), ('custom', 64000, -12800), ('custom', 65535, 32767), ('custom', 20000, -32768)]
    for name, G, O in pairs:
        f = SDB.build(src, name, G=G, O=O, log=lambda *a: None)
        G, O = struct.unpack_from('<Hh', f, SDB.CAVE + SDB.OPS['G'])[0], struct.unpack_from('<h', f, SDB.CAVE + SDB.OPS['O'])[0]
        cpu = C167(f); cpu._w16i(0xFE00, 4); cpu._w16i(0xFE02, 5); cpu._w16i(0xFE04, 0xC0); cpu._w16i(0xFE06, 3)
        us = list(range(0, 1024)); cases = 0; fails = 0
        for u in us:
            for old in (0, 1, rnd.randrange(0x10000), 0x8000, 0xFFFF):
                for pv in (0, 25900, rnd.randrange(0x10000), 0xFFFF):
                    ofs = rnd.choice((0, 0, 0, 0, 1000, 0xFFFF))
                    got = run(cpu, u, old, pv, ofs); exp = ref(u, old, pv, ofs, G, O)
                    nmax = max(nmax, got[3]); cases += 1
                    if got[:3] != exp or got[4]:
                        fails += 1
                        if fails < 5: print('FAIL', name, u, old, pv, ofs, got, exp)
        print('%-7s G %5d O %6d: %d cases, %d failures' % (name, G, O, cases, fails), flush=True)
        tot += cases; bad += fails
    # the stock pair in the window gives exactly what the stock pvdkds code (0x77F00..0x77F3A, R4) makes of the same u
    f = SDB.build(src, 'stock', log=lambda *a: None); G, O = struct.unpack_from('<Hh', src, 0x15474); d = 0
    cpu = C167(f); cpu._w16i(0xFE00, 4); cpu._w16i(0xFE02, 5); cpu._w16i(0xFE04, 0xC0); cpu._w16i(0xFE06, 3)
    for u in range(41, 983):
        cpu.phys_write16(0x3001F6, u); cpu._w16i(0xFE08, 0x07); cpu.ip = 0x7F00
        while cpu.code_phys() != 0x77F3A: cpu.step()
        st = cpu.R(4); d += ref(u, st, 0xFFFF, 0, G, O, mg=0)[0] != st
    print('stock pair vs stock pvdkds formula, u 41..982: %d differences' % d)
    print('TOTAL %d cases, %d failures, at most %d instructions' % (tot, bad, nmax))
    sys.exit(1 if bad or d else 0)
