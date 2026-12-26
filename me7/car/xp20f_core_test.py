"""xp20f_core_test.py: the 20FWHJ XP code (Extended Pressure (XP)\\xp_me70_build.py) on the C167 core, case by case,
against its specification and against the stock code run on the same inputs.  python car/xp20f_core_test.py
  ctgt   target: stock code 0x06ACEE..0x06AD6E then ctgt. PSSOL5 / PLSOL5 = stock word >> 1 whenever the stock word is not
         capped; past the cap the stock formula in 1/12.8 hPa (exact integer reference)
  lde    calc_LDE 0x045FB6..0x045FCE: XP with PLSOL5 = plsol_w>>1, PVD5 = pvdkds_w>>1 gives the stock byte; past 2560 the
         signed-byte saturated (PLSOL5>>7 - PVD5>>7)
  dp     use_KRKTE_2 0x0569DC..0x056A28: dP 0x30496A of XP (PS5) equals stock (ps_w = 2*PS5) wherever the stock
         0x30496C (ps_w * factor 0x30072D) is not at its 0xFFFF cap; past it dP = pu/2 - PS5*factor keeps falling;
         the constant branch (0x01981C.0 set) gives the stock dP
  rl     sub_049702 0x0497D6..0x049852 (cps): rl_w vs stock with ps_w = 2*state, pirg even
  sdx    the SD cave in XP form: spec (sensor floor((sat17(u*G/512)+O)/2), window, cap PVD5+margin, 17-bit filter, step),
         (the sensor term is the stock-form SD value >> 1 wherever that does not saturate: same identity as pvd)
  tail   cmt (0x049788): state = min(sat(state + step), sat0(ceiling - ofs/2)), PS_W not written on the way (stock's
         tail would store the half-unit state there), joins at 0x0497D6; with speed density's hook at 0x497A4 it goes
         through SD's cave instead (both orders)
  pvd    cpvd: the half-unit sensor input handed to the filter = stock conversion >> 1 wherever the stock one is not capped,
         = floor((sat17 + O)/2) past it; PVD5 selection (stock >> 1 below the limit, filter output above, PVDMX cap, SFPDSL)"""
import os, sys, struct, random, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..')); sys.path.insert(0, HERE)
import c167, c167_exec  # noqa
from c167 import C167
import me70
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod); return mod
XPB = _load('xpb', r'D:\Foundation\Extended Pressure (XP)\xp_me70_build.py')
SDB = _load('sdb', r'D:\Foundation\Speed Density\source\sd_me70_build.py')
RAM = XPB.RAM
rnd = random.Random(11)

def cpu_for(f):
    c = C167(f)
    for i, v in enumerate((4, 5, 0xC0, 3)): c._w16i(0xFE00 + 2 * i, v)
    return c
def go(c, start, stop, regs=None, limit=3000):
    if regs:
        for r, v in regs.items(): c.setR(r, v)
    c._w16i(0xFE12, 0xFA00); c._w16i(0xFF10, 0)          # SP, PSW
    c._w16i(0xFE08, start >> 16); c.ip = start & 0xFFFF
    n = 0
    while c.code_phys() != stop:
        c.step(); n += 1
        assert n < limit, 'runaway at %06X' % c.code_phys()
    return n
W = lambda c, a, v: c.phys_write16(a, v & 0xFFFF)
Rd = lambda c, a: c.phys_read16(a)

def t_ctgt(st, xp, N=20000):
    cs, cx = cpu_for(st), cpu_for(xp); fails = capped = 0
    for i in range(N):
        rl = rnd.choice((rnd.randrange(0, 0x3000), rnd.randrange(0x3000, 0x10000)))
        s = rnd.choice((0, 0, rnd.randrange(0, 0x400)))
        f = rnd.choice((rnd.randrange(0x3000, 0x6000), rnd.randrange(1, 0x10000)))
        pirg = rnd.randrange(0, 0x2000); v = rnd.choice((0x8000, rnd.randrange(0x6000, 0xA000), rnd.randrange(1, 0x10000)))
        pu = rnd.randrange(0x5000, 0x6800)
        for c in (cs, cx):
            for a, x in ((0x300BD8, rl), (0x301120, s), (0x30488A, f), (0x304890, pirg), (0x30106E, v), (0x304A90, pu)): W(c, a, x)
            go(c, 0x06ACEE, 0x06AD6E)
        assert Rd(cs, 0x301FF2) == Rd(cx, 0x301FF2) and Rd(cs, 0x301FF6) == Rd(cx, 0x301FF6)
        pss, pls = Rd(cs, 0x301FF6), Rd(cs, 0x301FF2)
        S = min(0xFFFF, rl + s)
        q = (S << 15) // (f >> 1) if f >> 1 else 0x10000
        ps5 = pss >> 1 if pss != 0xFFFF else min(0xFFFF, min(0xFFFF, q) + (pirg >> 1))
        if pss != 0xFFFF and pls != 0xFFFF: pl5 = pls >> 1
        else:
            capped += 1
            q2 = (ps5 << 15) // v if v else 0x10000
            pl5 = max(min(0xFFFF, q2), pu >> 1)
        got = (Rd(cx, RAM['PSSOL5']), Rd(cx, RAM['PLSOL5']))
        if got != (ps5, pl5):
            fails += 1
            if fails < 5: print('ctgt FAIL', hex(rl), hex(s), hex(f), hex(pirg), hex(v), hex(pu), got, (ps5, pl5))
    return N, fails, 'past the cap: %d' % capped

def t_lde(st, xp, N=40000):
    cs, cx = cpu_for(st), cpu_for(xp); fails = 0
    for i in range(N):
        ext = i % 2
        pl = rnd.randrange(0x10000); pv = rnd.randrange(0x10000)
        if ext: pl5, pv5 = rnd.randrange(0x10000), rnd.randrange(0x10000)
        else: pl5, pv5 = pl >> 1, pv >> 1
        cs.phys_write8(0x30089B, pl >> 8); cs.phys_write8(0x3008D1, pv >> 8); go(cs, 0x045FB6, 0x045FCE)
        W(cx, RAM['PLSOL5'], pl5); W(cx, RAM['PVD5'], pv5); go(cx, 0x045FB6, 0x045FCE)
        if ext: e = max(-128, min(127, (pl5 >> 7) - (pv5 >> 7))) & 0xFF
        else: e = cs.R(4) & 0xFF
        if cx.R(4) & 0xFF != e:
            fails += 1
            if fails < 5: print('lde FAIL', ext, hex(pl), hex(pv), hex(pl5), hex(pv5), hex(cx.R(4)), hex(e))
    return N, fails, ''

def t_dp(st, xp, N=30000):
    cs, cx = cpu_for(st), cpu_for(xp); fails = 0; mono = []
    for i in range(N):
        ps5 = rnd.randrange(0x8000) if i % 3 else rnd.randrange(0x10000); fak = rnd.randrange(256); pu = rnd.randrange(0x5000, 0x6800)
        const = (i % 10 == 0)
        for c in (cs, cx):
            c.phys_write8(0x30072D, fak); W(c, 0x304A90, pu)
        cs.phys_write16(0xF82A, min(0xFFFF, 2 * ps5)); W(cx, RAM['PS5'], ps5)
        for c in (cs, cx):
            # constant branch flag 0x01981C.0 lives in flash: emulate both by choosing the entry
            go(c, 0x0569B0 if const else 0x0569DC, 0x056A28)
        s = struct.unpack('<h', struct.pack('<H', cs.R(5)))[0]; x = struct.unpack('<h', struct.pack('<H', cx.R(5)))[0]
        if const or (ps5 < 0x8000 and (2 * ps5 * fak * 512) >> 16 < 0xFFFF):          # stock 0x30496C not at its cap
            if s != x:
                fails += 1
                if fails < 5: print('dp FAIL', const, hex(ps5), fak, hex(pu), s, x)
        else:
            e = max(-32768, min(32767, (pu >> 1) - min(0xFFFF, ps5 * fak * 512 >> 16)))
            if x != e:
                fails += 1
                if fails < 5: print('dp ext FAIL', hex(ps5), fak, hex(pu), x, e)
    return N, fails, ''

def t_rl(st, xp, N=20000):
    cs, cx = cpu_for(st), cpu_for(xp); fails = 0; worst = 0
    for i in range(N):
        s5 = rnd.randrange(0x8000); pirg = rnd.randrange(0, 0x2000) & ~1; f = rnd.randrange(0x3000, 0x6000)
        for c in (cs, cx):
            W(c, 0x304890, pirg); W(c, 0x30488A, f); W(c, 0x300E26, 0); W(c, 0x301122, 0)
        W(cs, 0xF82A, 2 * s5); W(cx, 0x30111C, s5)
        go(cs, 0x0497D6, 0x049856); go(cx, 0x0497D6, 0x049856)
        ok = Rd(cs, 0xF82C) == Rd(cx, 0xF82C) and Rd(cx, 0xF82A) == 2 * s5 and Rd(cx, RAM['PS5']) == s5
        if not ok:
            fails += 1
            if fails < 5: print('rl FAIL', hex(s5), hex(pirg), hex(f), Rd(cs, 0xF82C), Rd(cx, 0xF82C))
    # past 2560: rl keeps rising with PS5 (stock would stop at the ps_w cap)
    W(cx, 0x304890, 0x0C80); W(cx, 0x30488A, 0x4000); prev = 0; up = True
    for s5 in range(0x7000, 0xFFFF, 0x100):
        W(cx, 0x30111C, s5); go(cx, 0x0497D6, 0x049856); v = Rd(cx, 0xF82C); up &= v > prev; prev = v
    return N, fails + (0 if up else 1), 'rl rising past 2560: %s' % up

def sdx_ref(u, old, pv5, ofs, G, O, lo, hi, mg):
    if u < lo or u > hi: s = 0xFFFF
    else:
        p = (u << 5) * G; p14 = p >> 14
        v = (p14 + O) >> 1
        s = 0xFFFF if v > 0xFFFF else max(0, v)
    s = min(s, min(0xFFFF, pv5 + mg)); s = max(0, s - (ofs >> 1))
    new = (s + old) >> 1
    return new, (new - old) & 0xFFFF

def t_sdx(st, xp, N=0):
    fails = cases = same = 0; diffs = 0
    for name, G, O in (('stock', None, None), ('3bar', None, None), ('4bar', None, None), ('custom', 64000, -12800), ('custom', 65535, 32766), ('custom', 20000, -32768)):
        f = XPB.build(SDB.build(st, name, G=G, O=O, log=lambda *a: None), 'stock', log=lambda *a: None)
        p = XPB.sd_state(f)[1]
        c = cpu_for(f); cs = cpu_for(SDB.build(st, name, G=G, O=O, log=lambda *a: None))
        for u in range(0, 1024):
            for old in (0, 1, rnd.randrange(0x10000), 0x8000, 0xFFFF):
                pv5 = rnd.choice((0, 12950, rnd.randrange(0x10000), 0xFFFF)); ofs = rnd.choice((0, 0, 0, 1000))
                for a, v in ((0x3001EC, u), (0x30111C, old), (RAM['PVD5'], pv5), (0x300E26, ofs), (0x301118, 0x5A5A)): W(c, a, v)
                for r in range(16): c.setR(r, 0x1000 + r)
                go(c, 0xF4000, 0x0497D6, limit=200)
                bad = [r for r in range(16) if r not in (12, 13, 14, 15) and c.R(r) != 0x1000 + r]
                got = (Rd(c, 0x30111C), Rd(c, 0x301118)); exp = sdx_ref(u, old, pv5, ofs, p['G'], p['O'], p['lo'], p['hi'], p['margin'])
                cases += 1
                if got != exp or bad:
                    fails += 1
                    if fails < 5: print('sdx FAIL', name, u, old, pv5, ofs, got, exp, bad)
    return cases, fails, ''

def t_tail(st, xp, N=20000):
    c = cpu_for(xp); fails = 0
    for i in range(N):
        state, step, ceil = rnd.randrange(0x10000), rnd.choice((rnd.randrange(0x10000), rnd.randrange(0, 0x200), (-rnd.randrange(0, 0x200)) & 0xFFFF)), rnd.randrange(0x10000)
        ofs = rnd.choice((0, 0, 0, rnd.randrange(0x10000)))
        for a, v in ((0x30111C, state), (0x301118, step), (0x30111E, ceil), (0x300E26, ofs), (0xF82A, 0xA55A)): W(c, a, v)
        go(c, 0x049788, 0x0497D6, limit=100)
        ss = step - 0x10000 if step & 0x8000 else step
        e = min(max(0, min(0xFFFF, state + ss)), max(0, ceil - (ofs >> 1)))
        if Rd(c, 0x30111C) != e or Rd(c, 0xF82A) != 0xA55A:
            fails += 1
            if fails < 5: print('tail FAIL', hex(state), hex(step), hex(ceil), hex(ofs), hex(Rd(c, 0x30111C)), hex(e))
    # with SD (either order) the update goes through SD's cave
    q = lambda *a: None
    for name, f in (('SD then XP', XPB.build(SDB.build(st, '4bar', log=q), '4bar', log=q)),
                    ('XP then SD then XP', XPB.build(SDB.build(XPB.build(st, '4bar', log=q), '4bar', log=q), 'stock', log=q))):
        c = cpu_for(f); W(c, 0x301118, 5); go(c, 0x049788, 0x0F4000, limit=100)
        print('      %s: 0x049788 -> SD cave 0xF4000' % name)
    return N, fails, ''

def t_pvd(st, xp, N=0):
    """stop cpvd at its CALLS 02:C878 and read the filter input R13; then let it finish and check PVD5"""
    call_at = XPB.ENT['cpvd'] + [i for i in range(0, 200, 2) if xp[XPB.ENT['cpvd'] + i] == 0xDA and xp[XPB.ENT['cpvd'] + i + 1] == 0x02][0]
    fails = cases = 0
    for G, O in ((34624, -420), (42165, -1626), (56000, 1600), (64000, -12800), (65535, 32766), (20000, -32768)):
        f = bytearray(xp); struct.pack_into('<Hh', f, 0x15474, G, O); f = bytes(f); c = cpu_for(f)
        for u in range(0, 1024):
            W(c, 0xF87A, u); W(c, 0x3022E4, rnd.randrange(0x10000)); W(c, RAM['F5HI'], rnd.randrange(0x10000)); W(c, RAM['F5LO'], rnd.randrange(0x10000))
            pvdkds = rnd.randrange(0x10000); W(c, 0x3022EA, pvdkds); W(c, 0x3022EC, rnd.choice((0xFF00, 0xFFFF, rnd.randrange(0x10000))))
            sfp = rnd.random() < 0.1; W(c, 0x302D42, 1 if sfp else 0); W(c, RAM['PLSOL5'], rnd.randrange(0x10000))
            c.setR(4, 0x1234)
            go(c, XPB.ENT['cpvd'], call_at)
            in5 = c.R(13)
            p = (u << 5) * G; p14 = p >> 14; sv = min(0xFFFF, p14) + O
            e = min(0xFFFF, max(0, (p14 + O) >> 1))
            ok = in5 == e and ((not (p14 <= 0xFFFF and 0 <= sv <= 0xFFFF)) or in5 == sv >> 1)
            # finish: run to the RETS of cpvd (the return address is whatever was on the stack; stop at the RETS itself)
            n = 0
            while not (c.code_phys() >= XPB.ENT['cpvd'] and xp[c.code_phys()] == 0xDB and c.code_phys() < XPB.ENT['cinit']):
                c.step(); n += 1; assert n < 400
            hi = Rd(c, RAM['F5HI']); lim = (0xFFFF + min(O, 0)); lim = max(0, lim - 0x0A00) >> 1
            mx = Rd(c, 0x3022EC)
            if sfp: ep = Rd(c, RAM['PLSOL5'])
            elif hi < lim: ep = pvdkds >> 1
            else: ep = hi if mx >= 0xFF00 else min(hi, mx >> 1)
            ok &= Rd(c, RAM['PVD5']) == ep and c.R(4) == 0x1234 and Rd(c, 0x3022E2) == (0x1234 if (sfp or hi < lim) else min(0xFFFF, ep * 0x287 >> 9))
            cases += 1
            if not ok:
                fails += 1
                if fails < 5: print('pvd FAIL', G, O, u, hex(in5), hex(e), hex(Rd(c, RAM['PVD5'])), hex(ep), sfp)
    return cases, fails, ''

if __name__ == '__main__':
    st = me70.t5(); xp = XPB.build(st, 'stock', log=lambda *a: None)
    bad = 0
    for name, fn in (('ctgt', t_ctgt), ('lde', t_lde), ('dp', t_dp), ('rl', t_rl), ('sdx', t_sdx), ('tail', t_tail), ('pvd', t_pvd)):
        n, fl, note = fn(st, xp); bad += fl
        print('%-5s %6d cases, %d failures %s' % (name, n, fl, note), flush=True)
    print('TOTAL failures', bad); sys.exit(1 if bad else 0)
