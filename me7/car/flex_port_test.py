"""Emulator check of the ported sensorless flex v7 on one build (no closed loop needed).

    python car/flex_port_test.py <stock bin> [profile id]

The bin is patched with a synthetic ethanol file of the same software (KRKTE x1.377, KFZW1 +8 counts
everywhere, FKSTT x1.5, KFLDRX x1.10) and run in the virtual car. Each part of the patch is checked at
the instruction where its result is used, against the value computed here from the flash:
  boot     no resets; the fuel hook runs ~50 times a second; first start takes the fallback (the base fuel, x1.000)
  fuel     at the return into the stock code, R9 = KRKTE x ff >> 15
  crank    FKSTT after the factor = FKSTT x (1 + 0.5 x b / 128), b = blend of the fallback
  curve    blend and target for E10 ... E100 (octane curve) match the table interpolation
  ign      with b_ign forced to 64, the ignition sum stored = stock sum + 4 (8 counts x 64 / 128)
  boost    at b_ign 0 / 64 / 128, KFLDRX out = stock + (delta x b_ign >> 7)
  learn    B_LR, coolant, rpm and load inside the window, frm_w forced to 1.05: the factor rises
  refuel   B_TANK rising with the level 20 l -> 50 l: fill taken, search on, window and cap set
Prints one line per check and PASS / FAIL.
"""
import sys, os, struct, tempfile, random
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle
import me7_flex_v7_build as B

random.seed(5)
path = sys.argv[1]
pump = open(path, 'rb').read()
pid = sys.argv[2] if len(sys.argv) > 2 else None
ids = B.identify(pump); assert ids, 'not recognised'
pid = pid or ids[0]; P = B.PROFILES[pid]; B.configure(P)
eth = bytearray(pump)
kr = struct.unpack_from('<H', pump, B.KRKTE)[0]
struct.pack_into('<H', eth, B.KRKTE, round(kr * B.ff_of(85)))
for i in range(192): eth[B.KFZW1 + i] = (pump[B.KFZW1 + i] + 8) & 0xFF if pump[B.KFZW1 + i] not in range(0x78, 0x80) else pump[B.KFZW1 + i]
for i in range(12):
    v = struct.unpack_from('<H', pump, B.FKSTT + 2 * i)[0]; struct.pack_into('<H', eth, B.FKSTT + 2 * i, min(65535, round(v * 1.5)))
NKF = P['KFLDRX_NX'] * P['KFLDRX_NY']
for i in range(NKF):
    v = struct.unpack_from('<H', pump, B.KFLDRX_DATA + 2 * i)[0]; struct.pack_into('<H', eth, B.KFLDRX_DATA + 2 * i, min(65535, round(v * 1.10)))
MS = os.environ.get('MSCOPY')        # map switch present: its KFLDRX copy (data start) gets x0.9 so the selected map shows
if MS:
    msd = int(MS, 16); pump = bytearray(pump)
    for i in range(NKF):
        v = struct.unpack_from('<H', pump, msd + 2 * i)[0]; struct.pack_into('<H', pump, msd + 2 * i, round(v * 0.9))
    pump = bytes(pump)
    for i in range(len(pump)):
        if pump[i] != eth[i] and not (B.KRKTE <= i < B.KRKTE + 2 or B.KFZW1 <= i < B.KFZW1 + 192 or B.FKSTT <= i < B.FKSTT + 24 or B.KFLDRX_DATA <= i < B.KFLDRX_DATA + 2 * NKF): eth[i] = pump[i]
flash, info = B.patch(pump, bytes(eth), curve=B.CURVES['octane'], profile=pid)
B.configure(P)
if os.environ.get('DUMP'):                # write the flex bin (same ethanol file) and stop: another patcher goes on top next
    open(os.environ['DUMP'], 'wb').write(flash); sys.exit(0)
if os.environ.get('PREPATCHED'):          # run the bin given (flex first, other patchers after), not the one just built
    flash = bytearray(open(os.environ['PREPATCHED'], 'rb').read())
    if MS:
        for i in range(NKF):
            v = struct.unpack_from('<H', flash, msd + 2 * i)[0]; struct.pack_into('<H', flash, msd + 2 * i, round(v * 0.9))
    flash = bytes(flash); print('        running %s (flex applied first)' % os.path.basename(os.environ['PREPATCHED']))
t = tempfile.NamedTemporaryFile(suffix='.bin', delete=False); t.write(flash); t.close()
c = Car(flash); eng = Engine(c); veh = Vehicle(c, eng); e = c.e; L, h = e.cpu.L, e.cpu.h
FORCES = []                                    # the car re-feeds its own forces (force_clear) on some builds:
_feed = c.feed                                 # keep ours on top of them
def feed():
    _feed()
    for kind, a, x, y in FORCES:
        if kind == 'w': e.force_word(a, x)
        else: e.force_bit(a, x, y)
c.feed = feed
def fword(a, v): FORCES.append(('w', a, v, 0)); e.force_word(a, v)
def fbit(a, b, v): FORCES.append(('b', a, b, v)); e.force_bit(a, b, v)
def fclear(): FORCES.clear(); e.force_clear(); _feed()
W = P['WORK']; ram = lambda o: R(e, W + o)
fails = 0
def check(name, ok, msg):
    global fails
    fails += not ok
    print('%-7s %s  %s' % (name, 'PASS' if ok else 'FAIL', msg), flush=True)
def stop_at(a, n=60_000_000):
    L.cpu_set_bp(h, a); e.run(n); L.cpu_set_bp(h, 0xFFFFFFFF); return e.cpu.code_phys() == a

print('=== %s  (%s)  %s' % (pid, P['name'], os.path.basename(path)))
c.start(900, hook=eng)
c.run(100_000_000, hook=eng)
n0 = ram(6); t0 = e.states; c.run(80_000_000, hook=eng); rate = (ram(6) - n0) / ((e.states - t0) / e.clock_hz())
ff = R(e, 0x303E90); fb = 32768                                   # first start = the base fuel (2 Dec 2026)
check('boot', len(e.srst_reasons()) == 0 and (90 < rate < 110 if P.get('VARIANT') == 'Q' else 40 < rate < 60) and ram(8) == 2 and ff == fb,
      'resets %d, hook %.1f/s, source %d, ff %.4f (fallback %.4f)' % (len(e.srst_reasons()), rate, ram(8), ff / 32768, fb / 32768))
# fuel
QV = P.get('VARIANT') == 'Q'
ok = stop_at(P['FUEL_RET']); r9 = e.cpu.R(4 if QV else 9); ffn = R(e, 0x303E90)
exp = (kr * ffn) >> 15
check('fuel', ok and r9 == exp, ('R4' if QV else 'R9') + ' %d expected KRKTE %d x ff %.4f = %d' % (r9, kr, ffn / 32768, exp))
# crank
fk0, fk1, bl = ram(0x12), ram(0x14), ram(0xA)
M = 1024 + (((1536 - 1024) * bl) >> 7); expk = min(0xFFFF, (fk0 * M) >> 10)
check('crank', fk0 > 0 and abs(fk1 - expk) <= 1, 'FKSTT %d -> %d, blend %d, expected %d' % (fk0, fk1, bl, expk))
# curve
K = info['k']; tab = info['curve']; bad = 0; out = []
for E in (10, 20, 30, 40, 50, 60, 70, 80, 85, 100):
    v = int(B.ff_of(E) * 32768)
    for a, x in ((0x303E90, v), (0x303E92, v ^ 0xFFFF), (0x303E98, 128)): e.cpu.phys_write16(a, x)
    c.run(2_000_000, hook=eng)
    b_, tg = ram(0xA), ram(0x1C)
    mb = min(128, max(0, (v - 32768) * K >> 16)); i, fr = mb >> 3, mb & 7
    mt = 0 if v > int(info['ff_hi'] * 1.06 * 32768) else tab[i] + (((tab[i + 1] - tab[i]) * fr) >> 3)
    bad += (b_, tg) != (mb, mt); out.append('E%d %d%%' % (E, round(tg / 1.28)))
check('curve', not bad, ', '.join(out))
for a, x in ((0x303E90, fb), (0x303E92, fb ^ 0xFFFF)): e.cpu.phys_write16(a, x)
# ignition
fword(W + 0xC, 64)
if QV:                                   # 2004 code: word sum, KFZW x 255
    okb = stop_at(P['IGN_HOOK']); stock = e.cpu.R(2)
    oka = stop_at(P['IGN_HOOK'] + 4, 400); got = R(e, 0x300000 | (P['ZWSUM_W'] & 0x3FFF))
    sv = stock - 65536 if stock > 32767 else stock; g = got - 65536 if got > 32767 else got
    check('ign', okb and oka and g == max(-32768, min(32767, sv + 4 * 255)), 'stock sum %d (%.2f deg) -> stored %d (+%d = 4 counts x 255, b_ign 64)' % (sv, sv / 255 * 0.75, g, g - sv))
else:
    okb = stop_at(P['IGN_HOOK']); stock = e.cpu.R(6) & 0xFF
    oka = stop_at(P['IGN_HOOK'] + 4, 200); got = e.cpu.phys_read8(0x300000 | (P['ZWSUM'] & 0x3FFF))
    s = stock - 256 if stock > 127 else stock; g = got - 256 if got > 127 else got
    check('ign', okb and oka and g == max(-128, min(127, s + 4)), 'stock sum %d -> stored %d (b_ign 64, add 8 counts)' % (s, g))
# boost
_st = bytes.fromhex(P['BOOST_STORE_STOCK']); LDRX = (0xC1 << 14) | ((_st[6] | _st[7] << 8) & 0x3FFF)
res = []
for bign in (0, 64, 128):
    fword(W + 0xC, bign)
    ok1 = stop_at(P['BOOST_HOOK']); args = [e.cpu.R(i) for i in (12, 13, 14, 15)]
    ok2 = stop_at(P['BOOST_HOOK'] + 12, 4000); outv = R(e, LDRX)     # after the (hooked) store: the value KFLDRX's users read
    # stock value: the same lookup on the unpatched map, computed in the emulator by calling it again is not
    # possible here, so read base and delta at the cave's two lookups
    res.append((bign, ok1 and ok2, outv, args))
fclear()
base = res[0][2]
okb = all(r[1] for r in res)
S = round(base / 0.9) if MS else base            # with a map switch the virtual car runs cruise main OFF = aggressive map
dl = round(S * 1.10) - S                          # (x0.9 here) as the base; the delta is the stock map's x0.1
exp64 = base + (dl * 64 >> 7); exp128 = base + dl
okv = abs(res[1][2] - exp64) <= 2 and abs(res[2][2] - exp128) <= 2
check('boost', okb and okv and res[0][3][1] == P['KFLDRX_HDR'] >> 14,
      'KFLDRX out b_ign 0: %d, 64: %d (~%d), 128: %d (~%d)' % (base, res[1][2], exp64, res[2][2], exp128))
# learning window
f0 = R(e, 0x303E90)
lw, lb = P['B_LR']; fbit(lw, lb, 1)
fword(P['FRM_W'], int(1.05 * 32768)); fword(P['NMOT_W'], 2500 * 4); fword(P['RL_W'], int(50 / 0.0234375))
c.run(120_000_000, hook=eng)
f1 = R(e, 0x303E90); win = ram(0x28)
tm = e.cpu.phys_read8(P['TMOTLIN']) * 0.75 - 48; blr = (R(e, lw) >> lb) & 1
if f1 <= f0 + 300 and tm < 70:                   # the virtual car's coolant model is short of 70 degC on this build:
    tw = P['TMOTLIN'] & ~1; hi = P['TMOTLIN'] & 1   # hold TMOTLIN at 90 degC and run again
    other = e.cpu.phys_read8(tw + (1 - hi)); v = int((90 + 48) / 0.75)
    fword(tw, (v << 8 | other) if hi else (other << 8 | v))
    c.run(120_000_000, hook=eng); f1 = R(e, 0x303E90); win = ram(0x28)
    print('        (coolant model at %.0f degC on this build; TMOTLIN held at 90 degC for this check)' % tm)
fclear()
check('learn', f1 > f0 + 300 and win == 1, 'ff %.4f -> %.4f with frm 1.05 inside the window (learning flag %d)' % (f0 / 32768, f1 / 32768, win))
# refuel
if QV:                                   # 2004 code: own fill detection; first the saved level follows the level while running
    fword(P['FSTT_W'], 300); c.run(10_000_000, hook=eng); sv = R(e, 0x303E9C); fclear()
    check('level', sv == 300, 'saved level follows the level while running: %d (level 30.0 l)' % sv)
else:
    tb, tbit = P['B_TANK']
    fword(P['FSTT_W'], 500); fword(P['FSTT_REF'], 200)
    c.run(4_000_000, hook=eng)
    fbit(tb, tbit, 1); c.run(20_000_000, hook=eng)
    rf, se, cap, wlo, whi = ram(0x16), ram(0x22), R(e, 0x303E98), R(e, 0x303E94), R(e, 0x303E96)
    fclear()
    check('refuel', rf == 1 and se == 1 and 0 < cap <= 128 and wlo < whi,
          'fill taken %d, search %d, cap %d, window %.3f-%.3f' % (rf, se, cap, wlo / 32768, whi / 32768))
if MS:                                  # map switch trigger on: the aggressive KFLDRX (x0.9 here) is the base, delta on top
    mw, mb = [int(x, 0) for x in os.environ['MSBIT'].split(',')]
    outs = []
    for on in (0, 1):
        fbit(mw, mb, on); fword(W + 0xC, 128)
        stop_at(P['BOOST_HOOK']); stop_at(P['BOOST_HOOK'] + 12, 4000); outs.append(R(e, LDRX))
    fclear()
    ag, st = base + dl, S + dl                        # trigger bit 0 = cruise main OFF = aggressive; 1 = stock
    check('mapsw', abs(outs[0] - ag) <= 3 and abs(outs[1] - st) <= 3, 'b_ign 128, cruise main OFF (aggressive x0.9): %d (~%d), ON (stock): %d (~%d) = selected map + delta' % (outs[0], ag, outs[1], st))
check('resets', len(e.srst_reasons()) == 0, '%d' % len(e.srst_reasons()))
# key cycle: a settled factor in retained RAM is taken back at the next start
v = int(1.2 * 32768)
for a, x in ((0x303E90, v), (0x303E92, v ^ 0xFFFF), (0x303E94, 32768), (0x303E96, int(1.4 * 32768)), (0x303E9A, 0xA5)): e.cpu.phys_write16(a, x)
c.run(2_000_000, hook=eng)
keep = [(lo, bytes(e.cpu.phys_read8(a) for a in range(lo, hi))) for lo, hi in (((0x303000 if QV else 0x303180), 0x303F00), (0x309FFE, 0x310000))]
c2 = Car(flash); eng2 = Engine(c2); e2 = c2.e
for lo, data in keep:
    for i, x in enumerate(data): e2.cpu.phys_write8(lo + i, x)
c2.start(900, hook=eng2); c2.run(60_000_000, hook=eng2)
f2 = R(e2, 0x303E90)
check('keycyc', R(e2, W + 8) == 1 and abs(f2 - v) < 200 and len(e2.srst_reasons()) == 0,
      'next start: source %d, ff %.4f (stored 1.2000), settled %d' % (R(e2, W + 8), f2 / 32768, R(e2, W + 0x10)))
if QV:                                   # key cycle with a fill: saved 20.0 l at key-off, 50.0 l after the start
    for a, x in ((0x303E90, v), (0x303E92, v ^ 0xFFFF), (0x303E9C, 200)): e.cpu.phys_write16(a, x)
    fword(P['FSTT_W'], 200); c.run(4_000_000, hook=eng); fclear()          # let the ECU's own housekeeping run once
    keep = [(lo, bytes(e.cpu.phys_read8(a) for a in range(lo, hi))) for lo, hi in ((0x303000, 0x303F00), (0x309FFE, 0x310000))]
    c3 = Car(flash); eng3 = Engine(c3); e3 = c3.e
    for lo, data in keep:
        for i, x in enumerate(data): e3.cpu.phys_write8(lo + i, x)
    _f3 = c3.feed
    def f3(): _f3(); e3.force_word(P['FSTT_W'], 500)
    c3.start(900, hook=eng3)                                               # (a held word before start-up fails the RAM test)
    c3.feed = f3; e3.force_word(P['FSTT_W'], 500); c3.run(80_000_000, hook=eng3)
    rf, se, cap, wlo, whi, sv = R(e3, W + 0x16), R(e3, W + 0x22), R(e3, 0x303E98), R(e3, 0x303E94), R(e3, 0x303E96), R(e3, 0x303E9C)
    check('refuel', rf == 1 and se == 1 and 0 < cap <= 128 and wlo < whi and sv == 500 and len(e3.srst_reasons()) == 0,
          'saved 20.0 l, level 50.0 l: fill taken %d, search %d, cap %d, window %.3f-%.3f, saved now %d, resets %s' % (rf, se, cap, wlo / 32768, whi / 32768, sv, e3.srst_reasons()))
print('RESULT %s %s' % (pid, 'ALL PASS' if not fails else '%d FAIL' % fails))
os.unlink(t.name)
