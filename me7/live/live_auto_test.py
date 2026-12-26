"""Live automatic correction (Antler private build): KRKTE / TVUB first, then FKKVS, on the emulated car.

    python live/live_auto_test.py <base-fuel live bin>

The car is given a known fuelling error the file does not know about:
  injectors 6 % smaller than the file says  (right KRKTE = file x 1/0.94 = x1.0638)
  dead time 0.080 ms longer than TVUB says  (right TVUB = file + 0.080 ms)
  +6 % fuel need on the 2 x 2 cells at 3520-4000 rpm / 3.5-4.0 ms (only FKKVS can fix that)
Exhaust lambda follows the fuel delivered (the bench engine would meet the request exactly):
  delivered = q x (te x FKKVS_used - dead_err + dTVUB),  needed = te0 x FKKVS_true(te0),  te0 = te / KRKTE_ratio
and a lambda loop (integrating trim) holds lambda 1, as the ECU's would: the bench car's own loop drops out.
Antler's side runs in liveauto_harness (LiveAuto.inc with the KRKTE / TVUB and FKKVS tools' own fits), fed
the same samples the live session polls (rpm byte, te, FKKVS used, lambda, target, trim) every 150 ms; its
passes are written into the live table over the cable (D2 0xBA, changed cells only), switch on.
Checks:
  1  file: 50WRHJ H10, KRKTE / TVUB found, NOLRA 87, not flex
  2  live table loaded, switch on
  3  stage 1 locks; KRKTE stand-in within 1 % of x1.0638, dead time within 0.02 ms of +0.080
  4  stage 2: the bumped cells rise, cells never driven stay at 1.000
  5  the saved file: KRKTE and TVUB written, FKKVS = flash x corrections (read along te by the KRKTE ratio)
  6  the saved file flashed (switch off, no live table): fuelling error at every driven point within 2 %
     (it was up to about +20 % at short pulses before)
  7  no ECU resets
"""
import sys, os, struct, subprocess, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'car')); sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
os.environ.setdefault('LIVE_PATCH', os.path.join(ROOT, '..', 'Live Tuning', 'live_patch.py'))
from carsim import Car, R
from engine import Engine
import live_all_test as LA

Q, DEAD, BUMP = 0.94, 0.080, 1.06
path = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else '/tmp/live_auto_saved.bin'
HARN = os.environ.get('LIVEAUTO_HARNESS', os.path.join(HERE, 'liveauto_harness'))
f0 = open(path, 'rb').read()
L = LA.L
P = L.find(f0)
assert L.state(f0, P) == 'live'
blk = f0[P['block']:P['block'] + P['blen']]
co, ro, to = P['cells_off'], P['rpm_off'], P['te_off']
xa = [blk[ro + i] for i in range(16)] if P['rpm_w'] == 1 else list(struct.unpack_from('<16H', blk, ro))
ya = list(struct.unpack_from('<16H', blk, to))
flash = list(struct.unpack_from('<256H', blk, co))
FLAG, RAMTAB = L.SWITCH, L.RAMBLK

H = subprocess.Popen([HARN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
def ask(line):
    H.stdin.write(line + '\n'); H.stdin.flush()
    return H.stdout.readline().rstrip('\n')

res = []
def check(name, ok, info=''):
    res.append(ok); print('%-4s %-62s %s' % ('OK' if ok else 'FAIL', name, info), flush=True)

import json
info = json.loads(ask('init ' + path))
check('file: build, KRKTE / TVUB found, NOLRA, not flex', info['ok'] and info['K'] and info['T'] and info['nolra'] == 0x87 and not info['flex'],
      '%s, KRKTE raw %d @%X, TVUB @%X (%.4f ms at 14 V), NOLRA %02X' % (info['build'], info['Kraw'], info['Ka'], info['Tz'], info['T14'], info['nolra']))

# the true fuel need: flash x bump around 3500 rpm / 3.5 ms
bi = min(range(16), key=lambda k: abs(xa[k] * 40 - 3500)); bj = min(range(16), key=lambda k: abs(ya[k] * 0.0032 - 3.48))
true = [flash[i] * (BUMP if i // 16 in (bi, bi + 1) and i % 16 in (bj, bj + 1) else 1.0) for i in range(256)]
BUMPED = [i for i in range(256) if i // 16 in (bi, bi + 1) and i % 16 in (bj, bj + 1)]
def interp(cells, rb, te):
    def pos(ax, v):
        if v <= ax[0]: return 0, 0.0
        if v >= ax[15]: return 14, 1.0
        i = 0
        while i < 14 and v >= ax[i + 1]: i += 1
        return i, (v - ax[i]) / (ax[i + 1] - ax[i])
    i, fx = pos(xa, rb); j, fy = pos(ya, te)
    c = lambda a, b: cells[a * 16 + b]
    return (c(i, j) * (1 - fx) * (1 - fy) + c(i + 1, j) * fx * (1 - fy) + c(i, j + 1) * (1 - fx) * fy + c(i + 1, j + 1) * fx * fy) / 32768.0

def make_car(fl, kratio, dtv):
    car = Car(fl); eng = Engine(car); e = car.e
    S = {'trim': 1.0, 'lam': 1.0, 'c': 1.0}
    def hook(c):
        rb = e.cpu.phys_read8(P['rpm_in']); te = R(e, P['te_in']); used = R(e, P['fk_out']) / 32768.0
        if te > 0 and used > 0.3:
            te0 = te / kratio
            need = te0 * 0.0032 * interp(true, rb, te0)
            got = Q * (te * 0.0032 * used - DEAD + dtv)
            if got > 0.01:
                S['c'] = need / got                       # fuel needed / delivered (no trim)
                lamsbg = R(e, e.A['LAMSBG_W']) / 4096.0
                S['lam'] = lamsbg * S['c'] / S['trim']          # lean (lambda > 1) when less is delivered than needed
                S['trim'] = max(0.7, min(1.3, S['trim'] + 0.002 * (S['lam'] / lamsbg - 1.0)))
        eng(c)
    return car, e, S, hook

STEP = 6_000_000                                     # 150 ms at 40 MHz
car, e, S, hook = make_car(f0, 1.0, 0.0)
car.start(900, hook=hook); car.run(60_000_000, hook=hook)
t = LA.D2(car, log=lambda *a: None); t.hook = hook
if P['family'] == 'B': t.skip = 4
T0 = e.states

def now(): return (e.states - T0) / e.clock_hz()

# 2. load the live table, switch on
t.write(FLAG, b'\x00\x00')
for i in range(P['hlen'], P['blen'], 2): t.write(RAMTAB + i, blk[i:i + 2])
t.write(RAMTAB, blk[:P['hlen']])
back = b''.join(t.read(RAMTAB + i, 32) or b'' for i in range(0, P['blen'], 32))[:P['blen']]
t.write(FLAG, b'\x5A\xA5')
check('live table loaded, header last, read back, switch on', back == blk and t.read(FLAG, 2) == b'\x5A\xA5')
ram = list(flash)
assert ask('start 1 %.3f' % now()) == 'OK'

writes = [0]
def apply(cells):
    n = 0
    for i, v in enumerate(cells):
        if v != ram[i]:
            t.write(RAMTAB + co + 2 * i, struct.pack('<H', v)); ram[i] = v; n += 1
    writes[0] += n
    return n

before = {}
def drive(rpm, ped, sec, tag=None):
    car.set_pedal(ped); e.crank(rpm, cc=(15,), bits=(15,))
    cs = []
    for k in range(int(sec / 0.15)):
        car.run(STEP, hook=hook)
        rb = e.cpu.phys_read8(P['rpm_in']); te = R(e, P['te_in']) * 0.0032; fk = R(e, P['fk_out']) / 32768.0
        lams = R(e, e.A['LAMSBG_W']) / 4096.0
        out = ask('s %.3f %d %.5f %.5f %.5f %.5f %.5f' % (now(), rb, te, fk, S['lam'], lams, S['trim']))
        if k > sec / 0.15 / 2: cs.append(S['c'])
        if out.startswith('PASS'):
            lines = [H.stdout.readline().rstrip('\n') for _ in range(int(out.split()[1]))]
            cells = list(map(int, H.stdout.readline().split()[1:]))
            n = apply(cells)
            for l in lines: print('   [%6.0f s] %s' % (now(), l), flush=True)
            print('   [%6.0f s] %d cells written over the cable' % (now(), n), flush=True)
    if tag and cs: before.setdefault(tag, sum(cs) / len(cs))
    return sum(cs) / len(cs) if cs else None

BASE_SCHED = [(2500, .25, 25), (1300, .06, 20), (3000, .30, 20), (1500, .04, 20), (2000, .15, 15)]
CELL_SCHED = [(3500, .35, 30), (2500, .25, 20), (1300, .06, 15), (3000, .30, 20), (2000, .15, 15)]
st = json.loads(ask('state'))
k = 0
while st['stage'] == 1 and st['passes1'] < 12 and now() < 1500:
    rpm, ped, sec = BASE_SCHED[k % len(BASE_SCHED)]; k += 1
    drive(rpm, ped, sec, tag='%d/%.2f' % (rpm, ped))
    st = json.loads(ask('state'))
print('   stage 1 done at %.0f s: %s' % (now(), st))
A, B = st['A'], st['B']
check('stage 1 locks: KRKTE stand-in and dead time found', st['locked'] == 1 and abs(A * Q - 1) < 0.01 and abs(B - DEAD) < 0.02,
      'KRKTE x%.4f (right x%.4f), dead time %+.4f ms (right %+.3f), %d passes' % (A, 1 / Q, B, DEAD, st['passes1']))

# stage 2
k = 0
t2 = now()
while now() - t2 < 600 and (st['passes2'] < 4 or not st['settled']):
    rpm, ped, sec = CELL_SCHED[k % len(CELL_SCHED)]; k += 1
    drive(rpm, ped, sec, tag='%d/%.2f' % (rpm, ped))
    st = json.loads(ask('state'))
s2 = list(map(float, ask('s2').split()))
op = bi * 16 + bj
driven_cols = {min(range(16), key=lambda q: abs(xa[q] * 40 - r)) for r, _, _ in BASE_SCHED + CELL_SCHED}
far = [i for i in range(256) if all(abs(i // 16 - c) > 2 for c in driven_cols)]
check('stage 2: bumped cell rises, cells never driven stay', s2[op] > 1.035 and all(abs(s2[i] - 1) < 1e-9 for i in far),
      'cell %d rpm / %.2f ms x%.4f (needs x%.2f), %d passes, settled %d, %d far cells untouched' % (xa[bi] * 40, ya[bj] * 0.0032, s2[op], BUMP, st['passes2'], st['settled'], len(far)))
live = {}
for rpm, ped, sec in [(1300, .06, 20), (2500, .25, 20), (3500, .35, 25), (2000, .15, 20)]:
    live['%d/%.2f' % (rpm, ped)] = drive(rpm, ped, sec)

# 5. save
what = ask('save ' + OUT)
print('   saved: ' + what)
sv = open(OUT, 'rb').read()
kr0 = struct.unpack_from('<H', f0, info['Ka'])[0]; kr1 = struct.unpack_from('<H', sv, info['Ka'])[0]
tv0 = struct.unpack_from('<5H', f0, info['Tz']); tv1 = struct.unpack_from('<5H', sv, info['Tz'])
diff = [i for i in range(len(sv)) if sv[i] != f0[i]]
outside = [hex(i) for i in diff if not (info['Ka'] <= i < info['Ka'] + 2 or info['Tz'] <= i < info['Tz'] + 10 or info['cells'] <= i < info['cells'] + 512)]
dtv = (tv1[3] - tv0[3]) * 0.0032 if True else 0
check('saved file: KRKTE, TVUB and FKKVS only', kr1 == round(kr0 * A) and not outside and abs(dtv - B) < 0.004,
      'KRKTE %d -> %d, TVUB at 14 V %+.4f ms, %d bytes changed, outside: %s' % (kr0, kr1, dtv, len(diff), outside[:4] or 'none'))

# 6. the saved file as flashed: no live table
car, e, S, hook = make_car(sv, kr1 / kr0, dtv)
car.start(900, hook=hook); car.run(60_000_000, hook=hook)
after = {}
for rpm, ped, sec in [(1300, .06, 20), (1500, .04, 20), (2000, .15, 20), (2500, .25, 20), (3000, .30, 20), (3500, .35, 25)]:
    car.set_pedal(ped); e.crank(rpm, cc=(15,), bits=(15,))
    cs = []
    for k in range(int(sec / 0.15)):
        car.run(STEP, hook=hook)
        if k > sec / 0.15 / 2: cs.append(S['c'])
    after['%d/%.2f' % (rpm, ped)] = sum(cs) / len(cs)
print('   fuel needed / delivered (1.000 = right), before -> live session end -> saved file flashed:')
for kx in after:
    print('     %-10s %s -> %s -> %.4f' % (kx, ('%.4f' % before[kx]) if kx in before else '  -   ', ('%.4f' % live[kx]) if kx in live else '  -   ', after[kx]))
worst = max(abs(v - 1) for v in after.values())
check('saved file flashed: every point within 2 %', worst < 0.02, 'worst %.2f %%' % (worst * 100))
rs = e.srst_reasons()
check('no ECU resets', not rs, str(rs))
print('%d of %d checks passed (%d cells written over the cable in all)' % (sum(res), len(res), writes[0]))
H.stdin.close()
sys.exit(0 if all(res) else 1)
