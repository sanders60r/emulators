"""Live FKKVS on a sensorless-flex file, end to end on the emulated car (Antler private build, flex mode).

    python live/live_flex_test.py <flex + live bin> [ethanol % in the tank, default 55]

The bench engine normally meets the ECU's fuel request exactly, so FKKVS and the flex factor would not
show in lambda. Here the exhaust lambda follows the fuel actually delivered:
    lambda = lamsbg / fr x (ff_true x FKKVS_flash) / (sf_ff x FKKVS_used)
ff_true = the tank's real fuel factor (stoich ratio vs the file's base fuel), FKKVS_flash = the flashed
table at the lookup's own inputs (the flashed map is taken as right), FKKVS_used = what the ECU used
(RAM table when the switch is on). So a +8 % cell is 8 % rich, and flex learning sees what a car sees.

Cable side as Antler: 0xBA 2-byte writes, 0xBB reads (D2 class of live_all_test). Checks:
  1  flex found in the file (C++ liveflex::detect), window and base fuel read from it
  2  flex settles on the tank: sf_ff -> ff_true, learning flag seen over the cable\n     (bench limit: the virtual car's lambda loop drops out, so the test runs an integrating trim on the\n     physical lambda and hands it to flex through frm_w with B_LR held)
  3  2500 rpm part load (inside): FKKVS cell +8 %: sf_ff moves to chase it (what the warning is for)
  4  cell put back: lambda back on target
  5  idle (outside the window): the same edit: trim takes it, sf_ff does not move, sf_learn 0
  6  zones from the polled samples (C++ liveflex::Zones): the cruise cell is 'seen', idle cell is not
  7  no ECU resets
"""
import sys, os, struct, subprocess, json
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'car')); sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
os.environ.setdefault('LIVE_PATCH', os.path.join(ROOT, '..', 'Live Tuning', 'live_patch.py'))
from carsim import Car, R
from engine import Engine
import live_all_test as LA

path = sys.argv[1]
ETH = float(sys.argv[2]) if len(sys.argv) > 2 else 55.0
HARNESS = os.environ.get('LIVEFLEX_HARNESS', os.path.join(HERE, 'liveflex_harness'))   # built from LiveFlex.inc
f = open(path, 'rb').read()
L = LA.L
P = L.find(f)
assert L.state(f, P) == 'live', 'needs a live file'
blk = f[P['block']:P['block'] + P['blen']]
co, ro, to = P['cells_off'], P['rpm_off'], P['te_off']
xa = [blk[ro + i] for i in range(16)] if P['rpm_w'] == 1 else list(struct.unpack_from('<16H', blk, ro))
ya = list(struct.unpack_from('<16H', blk, to))
cells = list(struct.unpack_from('<256H', blk, co))
FLAG, RAMTAB = L.SWITCH, L.RAMBLK

res = []
def check(name, ok, info=''):
    res.append(ok); print('%-4s %-60s %s' % ('OK' if ok else 'FAIL', name, info), flush=True)

# 1. the C++ side: what Antler will say about this file
det = json.loads(subprocess.check_output([HARNESS, 'detect', path]).decode())
check('flex found in the file (liveflex::detect)', det['flex'] == 1,
      'v%s, %d-%d rpm, load %.0f-%.0f %%, base E%d, sf_learn %06X' % (det['version'], det['nLo'], det['nHi'], det['rlLo'], det['rlHi'], det['base'], det['learn']))
BASE = det['base']
def ff_of(p): return float(subprocess.check_output([HARNESS, 'ffof', str(BASE), str(p)]).decode())
FF_TRUE = ff_of(ETH)
print('tank E%.0f on a base-E%d file: true fuel factor %.4f' % (ETH, BASE, FF_TRUE))

def interp(rb, te):          # FKKVS of the flashed table at the lookup inputs (bilinear, clamped)
    def pos(ax, v):
        if v <= ax[0]: return 0, 0.0
        if v >= ax[15]: return 14, 1.0
        i = 0
        while i < 14 and v >= ax[i + 1]: i += 1
        return i, (v - ax[i]) / (ax[i + 1] - ax[i])
    i, fx = pos(xa, rb); j, fy = pos(ya, te)
    c = lambda a, b: cells[a * 16 + b]
    return (c(i, j) * (1 - fx) * (1 - fy) + c(i + 1, j) * fx * (1 - fy) + c(i, j + 1) * (1 - fx) * fy + c(i + 1, j + 1) * fx * fy)

car = Car(f); eng = Engine(car); e = car.e
W = 0x3011C0 if not det['q'] else 0x302280
SF, LEARN = 0x303E90, det['learn']
RL = e.A['RL_W']
import json as _j
PROF = _j.load(open(os.path.join(ROOT, 'car', 'flex_profiles.json')))
PR = next(v for v in PROF.values() if v['FUEL_HOOK'] == int(_j.loads(subprocess.check_output([HARNESS, 'hook', path]).decode())['fuel']))
FRM, (LRW, LRB) = PR['FRM_W'], PR['B_LR']
# Bench limit: the virtual car's own lambda loop drops out after ~10 s (and does not engage with a real
# fuelling error), so the test runs the loop: an integrating trim on the physical lambda, handed to flex
# through frm_w with B_LR held, as the ECU's controller would. Fuel delivered follows the trim too.
S = {'trim': 1.0, 'lam': 1.0, 'loop': False}
_feed = car.feed
def feed():
    _feed()
    if S['loop']:
        e.force_word(FRM, int(S['trim'] * 32768)); e.force_bit(LRW, LRB, 1)
car.feed = feed
def hook(c):
    rb = e.cpu.phys_read8(P['rpm_in']); te = R(e, P['te_in']); used = R(e, P['fk_out']); ff = R(e, SF)
    if used > 1000 and ff > 1000 and te > 0:
        lam_ol = FF_TRUE * interp(rb, te) / (ff / 32768.0 * used)      # lambda with no trim
        S['lam'] = lam_ol / S['trim']
        if S['loop']:
            S['trim'] = max(0.75, min(1.25, S['trim'] + 0.002 * (S['lam'] - 1.0)))
            e.force_word(FRM, int(S['trim'] * 32768)); e.force_bit(LRW, LRB, 1)
    eng(c)

car.start(900, hook=hook); car.run(60_000_000, hook=hook)
S['loop'] = True
t = LA.D2(car, log=lambda *a: None); t.hook = hook
if P['family'] == 'B': t.skip = 4
rd = lambda a: struct.unpack('<H', t.read(a, 2))[0]

samples = []   # rpm byte, te, learn, rl (what the live screen polls)
STEP = int(0.15 * e.clock_hz())
def run(sec, sample=True):
    n = int(sec / 0.15)
    for _ in range(n):
        car.run(STEP, hook=hook)
        if sample:
            samples.append((e.cpu.phys_read8(P['rpm_in']), R(e, P['te_in']), R(e, LEARN), R(e, RL) * 0.0234375))
def lam(): return S['lam']
def fr(): return S['trim']
def avg(fn, sec):
    v = []
    for _ in range(int(sec / 0.15)):
        car.run(STEP, hook=hook); v.append(fn())
        samples.append((e.cpu.phys_read8(P['rpm_in']), R(e, P['te_in']), R(e, LEARN), R(e, RL) * 0.0234375))
    return sum(v) / len(v)
def op_cell():
    rb = e.cpu.phys_read8(P['rpm_in']); te = R(e, P['te_in'])
    i = min(range(16), key=lambda k: abs(xa[k] - rb)); j = min(range(16), key=lambda k: abs(ya[k] - te))
    return i * 16 + j, rb, te

# 2. settle flex on the tank at cruise (in the window)
car.set_pedal(0.25); e.crank(2500, cc=(15,), bits=(15,))
ff_start = R(e, SF) / 32768
for k in range(12):
    run(10)
    ffn = rd(SF) / 32768
    if abs(ffn - FF_TRUE) < 0.01 and R(e, W + 0x22) == 0: break
run(15)
ff_set = rd(SF) / 32768; seen_learn = rd(LEARN)
check('flex settles on the tank (cruise 2500 rpm)', abs(ff_set - FF_TRUE) < 0.015 and seen_learn == 1,
      'sf_ff %.4f -> %.4f (true %.4f, E%.0f), sf_learn read over the cable %d, lambda %.3f, trim %.3f' % (ff_start, ff_set, FF_TRUE, ETH, seen_learn, lam(), fr()))

def load_table():
    t.write(FLAG, b'\x00\x00')
    for i in range(P['hlen'], P['blen'], 2): t.write(RAMTAB + i, blk[i:i + 2])
    t.write(RAMTAB, blk[:P['hlen']])
    back = b''.join(t.read(RAMTAB + i, 32) or b'' for i in range(0, P['blen'], 32))[:P['blen']]
    t.write(FLAG, b'\x5A\xA5')
    return back == blk

def edit_phase(name, rpm, pedal, secs, step=1.08):
    car.set_pedal(pedal); e.crank(rpm, cc=(15,), bits=(15,))
    run(20)
    cell, rb, te = op_cell()
    ff0 = rd(SF) / 32768; l0 = avg(lam, 3); fr0 = avg(fr, 3); learn0 = rd(LEARN)
    a = RAMTAB + co + 2 * cell
    t.write(a, struct.pack('<H', min(0xFFFF, round(cells[cell] * step))))
    learn_seen = 0; ffs = []
    for k in range(int(secs / 5)):
        run(5); learn_seen |= rd(LEARN); ffs.append(rd(SF) / 32768)
    ff1 = ffs[-1]; fr1 = avg(fr, 3); l1 = avg(lam, 3)
    t.write(a, struct.pack('<H', cells[cell]))
    print('   %s: cell %d (%d rpm / %.2f ms) +%.0f %%: sf_ff %.4f -> %.4f, trim %.3f -> %.3f, lambda %.3f -> %.3f, learning %d/%d' % (
        name, cell, xa[cell // 16] * 40, ya[cell % 16] * 0.0032, (step - 1) * 100, ff0, ff1, fr0, fr1, l0, l1, learn0, learn_seen))
    print('      sf_ff every 5 s: ' + ' '.join('%.4f' % x for x in ffs))
    return cell, ff0, ff1, fr0, fr1, learn0, learn_seen

ok = load_table()
check('live table loaded, header last, read back, switch on', ok)

# 3. cruise: inside the window (straight after settling: the bench's throttle model does not come back
#    to part load after an idle phase, so cruise goes first)
cc, b0, b1, bfr0, bfr1, bl0, bls = edit_phase('cruise', 2500, 0.25, 60)
check('cruise cell +8 %: sf_ff chases the edit (learning)', b1 < b0 - 0.004 and bls == 1,
      'sf_ff %+.2f %% in 60 s, learning seen %d' % ((b1 / b0 - 1) * 100, bls))
run(20); lb = avg(lam, 3)
check('cell put back: lambda back on target', abs(lb - 1.0) < 0.02, 'lambda %.3f' % lb)

# 4. idle: outside the window
ci, a0, a1, afr0, afr1, al0, als = edit_phase('idle', 900, 0.0, 40)
check('idle cell +8 %: trim takes it, sf_ff frozen, not learning', abs(a1 - a0) < 0.002 and als == 0 and afr1 < afr0 - 0.02,
      'sf_ff %+.2f %%, trim %+.1f %% , learning seen %d' % ((a1 / a0 - 1) * 100, (afr1 - afr0) * 100, als))
t.write(FLAG, b'\x00\x00')

# 6. zones from the samples, in Antler's own C++
csv = '/tmp/live_flex_samples.csv'
with open(csv, 'w') as o:
    for s in samples: o.write('%d,%d,%d,%.3f\n' % s)
z = json.loads(subprocess.check_output([HARNESS, 'zones', path, csv, str(ci), str(cc)]).decode())
check('zones: cruise cell seen in the window, idle cell not', z['risk'][1] == 2 and z['risk'][0] == 0,
      'idle cell %d -> %d, cruise cell %d -> %d, %d cells seen, %d maybe, te/rl %.2f' % (ci, z['risk'][0], cc, z['risk'][1], z['seen'], z['maybe'], z['k']))
print('   zone map (rows te, cols rpm; S seen, m maybe, . none):')
for row in z['map']: print('      ' + row)

# 7.
rs = car.e.srst_reasons()
check('no ECU resets', not rs and not t.resets, str(rs))
print('%d of %d checks passed' % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
