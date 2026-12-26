"""Emulator check of sensorless flex v7.3 (fill-safe timing cap) on one build, against v7.2 on the same scenes.

    python car/flex_v73_test.py <stock bin> [profile id] [patched bin] [--v72]

Scenes (each in a fresh virtual car; retained RAM set as the car would have it):
  norise   refuel flag with the level not going up (ref 32.2 l, level 32.1 l; 11:07 log): not a fill.
           v7.3: window and cap kept, no search.  (v7.2: "nothing known" -> window opened, cap 0)
  fill     a real fill 26.7 l -> 53.5 l (13:00 log): search, window and cap from the litres. Same as v7.2.
  nofill   settled E52, window 1.032-1.389, cap 108; trim held 12 % rich (beyond tol_big 8 %) in the learning window until the
           "fuel moved with no fill" guard trips.  v7.3: search again, window and cap kept; timing at base
           while the trim is off.  (v7.2: window opened, cap 0)
  escape   the same, trim kept rich: the factor reaches the window edge, then the escape opens the window
           and zeroes the cap (unchanged in v7.3: fuel outside what the fills allow).
  replay   the 13:00 drive: settled E71 with the window open and cap 0 (as the 11:07 log), fill 26.7 -> 53.5 l,
           the fuel at the injectors E52 first, then E35 once the tank mixes (closed loop: frm = true / ff).
           v7.3: the cap from the fill stays, the factor ends at E35.  (v7.2: cap 0 after the guard trips)
"""
import sys, os, struct, importlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle

args = [a for a in sys.argv[1:] if not a.startswith('--')]
B = importlib.import_module('me7_flex_v72_build' if '--v72' in sys.argv else 'me7_flex_v7_build')
pump = open(args[0], 'rb').read()
pid = args[1] if len(args) > 1 else B.identify(pump)[0]; P = B.PROFILES[pid]; B.configure(P)
flash, info = B.patch(pump, curve=B.CURVES['octane'], profile=pid); B.configure(P)
if len(args) > 2: flash = open(args[2], 'rb').read(); assert flash[B.FUEL_HOOK:B.FUEL_HOOK + 4] == B.HOOKS[0][2]   # a ready-made file, tested as it is
QV = P.get('VARIANT') == 'Q'; W = P['WORK']
FF, WLO, WHI, CAP, ST = 0x303E90, 0x303E94, 0x303E96, 0x303E98, 0x303E9A
fails = 0
def check(name, ok, msg):
    global fails; fails += not ok
    print('%-7s %s  %s' % (name, 'PASS' if ok else 'FAIL', msg), flush=True)
q = lambda v: int(round(v * 32768))

class Scene:
    def __init__(s):
        s.c = Car(flash); s.eng = Engine(s.c); s.e = s.c.e; s.F = {}
        _feed = s.c.feed
        def feed():
            _feed()
            for (kind, a, b), v in list(s.F.items()):
                if kind == 'w': s.e.force_word(a, v)
                else: s.e.force_bit(a, b, v)
        s.c.feed = feed
        s.c.start(900, hook=s.eng); s.c.run(100_000_000, hook=s.eng)
    def r(s, a): return R(s.e, a)
    def w(s, a, v): s.e.cpu.phys_write16(a, v)
    def ram(s, o): return R(s.e, W + o)
    def fw(s, a, v): s.F[('w', a, 0)] = v; s.e.force_word(a, v)
    def fb(s, a, b, v): s.F[('b', a, b)] = v; s.e.force_bit(a, b, v)
    def run(s, n): s.c.run(n, hook=s.eng)
    def secs(s): return s.e.states / s.e.clock_hz()
    def state(s, ff, wlo, whi, cap, settled=True):
        s.w(FF, q(ff)); s.w(FF + 2, q(ff) ^ 0xFFFF); s.w(WLO, q(wlo)); s.w(WHI, q(whi)); s.w(CAP, cap); s.w(ST, 0xA5 if settled else 0)
        s.w(W + 0x10, 1 if settled else 0); s.w(W + 0x22, 0)                   # converged this start, not searching
    def window(s, frm):                                                         # inside the learning window, trim frm
        lw, lb = P['B_LR']; s.fb(lw, lb, 1); s.fw(P['NMOT_W'], 2500 * 4); s.fw(P['RL_W'], int(50 / 0.0234375))
        tw = P['TMOTLIN'] & ~1; hi = P['TMOTLIN'] & 1; other = s.e.cpu.phys_read8(tw + (1 - hi)); v = int((90 + 48) / 0.75)
        s.fw(tw, (v << 8 | other) if hi else (other << 8 | v)); s.fw(P['FRM_W'], q(frm))
    def fill(s, before, now):                                                   # level before / after (0.1 l)
        if QV:
            s.w(0x303E9C, before); s.fw(P['FSTT_W'], now)                       # 2004 code: saved level vs level after the start
            s.w(W + 0x16, 0); s.w(W + 6, 0)                                     # decided again, as at a new start
            t0 = s.secs()                                                       # it decides 5 s after the start
            while s.ram(0x16) == 0 and s.secs() - t0 < 15: s.run(4_000_000)
        else:
            s.fw(P['FSTT_W'], now); s.fw(P['FSTT_REF'], before); s.run(2_000_000)
            tb, tbit = P['B_TANK']; s.fb(tb, tbit, 1)
    def show(s): return 'ff %.3f window %.3f-%.3f cap %d search %d nofill %d settled %d bign %d' % (
        s.r(FF) / 32768, s.r(WLO) / 32768, s.r(WHI) / 32768, s.r(CAP), s.ram(0x22), s.ram(0x26), s.ram(0x10), s.ram(0xC))

V = 'v7.2' if '--v72' in sys.argv else 'v7.3'
print('=== %s %s  (%s)' % (pid, V, os.path.basename(args[0])))
# ---- norise
if not QV:
    s = Scene(); s.state(1.311, 1.032, 1.389, 108); s.run(2_000_000)
    s.fill(322, 321); s.run(20_000_000)
    ok = s.ram(0x16) == 1 and s.ram(0x22) == 0 and s.r(CAP) == 108 and s.r(WLO) == q(1.032) and s.r(WHI) == q(1.389)
    check('norise', ok if V == 'v7.3' else True, 'flag with 32.2 l -> 32.1 l: taken %d, %s' % (s.ram(0x16), s.show()))
    s = Scene(); s.state(1.311, 1.032, 1.389, 108); s.run(2_000_000)
    s.fill(320, 325); s.run(20_000_000)
    ok = s.ram(0x16) == 1 and s.ram(0x22) == 0 and s.r(CAP) == 108
    check('noise', ok if V == 'v7.3' else True, 'flag with +0.5 l (under 1.0 l): %s' % s.show())
# ---- fill
s = Scene(); s.state(1.286, 0.9, 1.6, 0); s.run(2_000_000)
s.fill(267, 535); s.run(30_000_000)
capf = s.r(CAP)
check('fill', s.ram(0x16) == 1 and s.ram(0x22) == 1 and 0 < capf <= 128 and s.r(WLO) > q(0.95) and s.r(WHI) < q(1.55),
      'fill 26.7 -> 53.5 l: %s' % s.show())
# ---- nofill + escape
s = Scene(); s.state(1.185, 1.032, 1.389, 108); s.run(2_000_000)
s.window(0.88); t0 = s.secs()
while s.ram(0x26) == 0 and s.secs() - t0 < 40: s.run(10_000_000)
tn = s.secs() - t0; capn, wl, wh, bign = s.r(CAP), s.r(WLO), s.r(WHI), s.ram(0xC)
if V == 'v7.3':
    check('nofill', s.ram(0x26) == 1 and s.ram(0x22) == 1 and capn == 108 and wl == q(1.032) and wh == q(1.389),
          'guard after %.1f s: %s' % (tn, s.show()))
else:
    check('nofill', s.ram(0x26) == 1, 'guard after %.1f s: %s' % (tn, s.show()))
t0 = s.secs()
while s.r(FF) > s.r(WLO) and s.secs() - t0 < 60: s.run(10_000_000)
edge = s.r(FF) == s.r(WLO)
s.w(W + 0x1A, max(0, B.CFG and (flash[B.CFG + 0x1C] | flash[B.CFG + 0x1D] << 8) - 20))     # skip most of the escape wait
s.run(10_000_000)
check('escape', edge and s.r(CAP) == 0 and s.r(WLO) < q(0.95) and s.r(WHI) > q(1.55),
      'factor on the window edge %s, then: %s' % (edge, s.show()))
# ---- replay of the 13:00 drive
s = Scene(); s.state(1.286, 0.9, 1.6, 0); s.run(2_000_000)
s.fill(267, 535); s.run(10_000_000); capr = s.r(CAP)
true, t0, phase2, log = B.ff_of(52) if hasattr(B, 'ff_of') else 1.185, s.secs(), None, []
tail = 0
while s.secs() - t0 < 400:
    ff = s.r(FF) / 32768
    if phase2 is None and s.ram(0x10) == 1: phase2 = s.secs() - t0; true = B.ff_of(35)   # converged: now the mixed tank arrives
    s.window(true / ff); s.run(4_000_000)
    if phase2 is not None and s.ram(0x10) == 1 and s.ram(0x22) == 0 and abs(ff - true) < 0.005:
        tail += 1
        if tail > 20: break
    if int(s.secs()) % 20 == 0: log.append('%.0fs ff %.3f cap %d nofill %d' % (s.secs() - t0, ff, s.r(CAP), s.ram(0x26)))
end = s.r(FF) / 32768
if V == 'v7.3':
    check('replay', s.r(CAP) == capr and capr > 0 and abs(end - B.ff_of(35)) < 0.015,
          'cap after the fill %d, settled on E52 at %.0f s, end: %s (E35 = %.3f)' % (capr, phase2 or -1, s.show(), B.ff_of(35)))
else:
    check('replay', True, 'cap after the fill %d, settled on E52 at %.0f s, end: %s' % (capr, phase2 or -1, s.show()))
print('RESULT %s %s %s' % (pid, V, 'ALL PASS' if not fails else '%d FAIL' % fails))
