"""Log replay (list item 5): drive the virtual 50GPHJ car from a logged drive and compare what
the emulated ECU computes with what the real ECU logged, or what another bin would have done.

    python car/replay.py LOG.csv [--bin BIN] [--out replay.csv] [--report replay.txt]
    python car/replay.py LOG.csv --bin STOCK.bin --vs TUNE.bin  # same log on two bins: what changes
    python car/replay.py --make-log out.csv [--bin BIN]       # synthetic log from a virtual pull

Inputs taken from the log (Antler / VolvoLogger CSV, header row; any of the names below):
  time                      time / Time / t (s or ms; ms when the step is > 5)
  rpm                       nmot_w, nmot
  pedal                     wped_w, wped                    (% -> pedal duty, calibrated)
  airflow                   mshfm_w                         (MAF ADC servoed until the ECU reads it)
  boost                     pvdkds_w, pvdk_w                (boost sensor before the throttle)
  speed                     vfzg_w, vfzg                    (ABS speed frame on CAN)
  coolant                   tmotlin, tmot
Without mshfm_w the airflow comes from the engine model (car/engine.py) at the logged boost.

Outputs compared (log name -> emulator): rl_w, rlsol_w, plsol_w, ldtvm, zwout, lamsbg_w, te_w,
wdkba, rlmax_w. Per channel: mean difference, mean |difference|, correlation, and the rows
where they part most.
"""
import sys, os, csv, math, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle, STEP_S
from wot import rd

IN = dict(time=('time', 'Time', 't', 'TIME', 'Time(s)'), rpm=('nmot_w', 'nmot'), pedal=('wped_w', 'wped'),
          maf=('mshfm_w',), boost=('pvdkds_w', 'pvdk_w', 'pvdkds'), speed=('vfzg_w', 'vfzg'),
          coolant=('tmotlin', 'tmot'))
OUT = [('rl_w', 'rl'), ('rlsol_w', 'rlsol'), ('plsol_w', 'plsol'), ('ldtvm', 'ldtvm'), ('zwout', 'zwout'),
       ('lamsbg_w', 'lamsbg'), ('te_w', 'te'), ('wdkba', 'wdkba'), ('rlmax_w', 'rlmax')]
ALIAS = {'rl_w': ('rl_w', 'rl'), 'rlsol_w': ('rlsol_w', 'rlsol'), 'plsol_w': ('plsol_w', 'plsol'),
         'lamsbg_w': ('lamsbg_w', 'lamsbg'), 'te_w': ('te_w', 'te'), 'wdkba': ('wdkba', 'wdkba_w'),
         'rlmax_w': ('rlmax_w', 'rlmax'), 'ldtvm': ('ldtvm',), 'zwout': ('zwout',)}


def read_log(path):
    with open(path, newline='', encoding='utf-8', errors='ignore') as f:
        head = f.read(4096); f.seek(0)
        delim = max(',;\t', key=head.count)
        rows = list(csv.reader(f, delimiter=delim))
    hdr = [h.strip() for h in rows[0]]
    data = []
    for r in rows[1:]:
        try: data.append([float(x) if x.strip() else math.nan for x in r[:len(hdr)]])
        except ValueError: continue
    col = {h: i for i, h in enumerate(hdr)}
    def pick(names):
        for n in names:
            if n in col: return col[n]
        low = {h.lower(): i for h, i in col.items()}
        for n in names:
            if n.lower() in low: return low[n.lower()]
        return None
    idx = {k: pick(v) for k, v in IN.items()}
    if idx['time'] is None: raise SystemExit('no time column in %s' % path)
    t = [r[idx['time']] for r in data]
    if len(t) > 2 and (t[-1] - t[0]) / (len(t) - 1) > 5: t = [x / 1000.0 for x in t]   # ms
    return hdr, col, data, idx, t


class PedalMap:
    """wped (%) <-> pedal duty for this bin, measured once (the ECU's own pedal characteristic)."""
    def __init__(self, flash):
        c = Car(flash); c.start(900); self.pts = []
        for d in (0.08, 0.12, 0.16, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65):
            c.set_pedal(d); c.run(600_000); self.pts.append((rd(c.e, 'wped'), d))
        self.pts.sort()
    def duty(self, wped):
        p = self.pts
        if wped <= p[0][0]: return p[0][1]
        for (w0, d0), (w1, d1) in zip(p, p[1:]):
            if wped <= w1: return d0 + (d1 - d0) * (wped - w0) / max(1e-6, w1 - w0)
        return p[-1][1]


class Replayer:
    def __init__(self, flash, pedalmap=None):
        self.c = Car(flash); self.eng = Engine(self.c); self.pm = pedalmap or PedalMap(flash)
        self.maf_target = None; self.boost = None
        self.c.start(900, hook=self.eng)
        self.maf = 0x0C0
    def hook(self, car):
        e = car.e
        if self.boost is not None:
            self.eng.pvdk = self.boost
            if abs(car.pvdk - self.boost) > 3: car.pvdk = self.boost; car.feed()
            self.eng.rpm = R(e, 0xF410) * 0.25; self.eng.ps = self.eng.solve_ps(self.eng.rpm)
            self.eng.mdot = self.eng.cyl_flow(self.eng.ps, self.eng.rpm) * 3600.0
        else:
            self.eng(car)                       # model boost and airflow
            return
        target = self.maf_target if self.maf_target is not None else self.eng.mdot
        ecu = R(e, 0xF388) * 0.1
        self.maf = max(0x30, min(0x3FF, self.maf + 0.02 * (target - ecu)))
        e.adc(0, int(self.maf))
    def apply(self, rpm=None, wped=None, maf=None, boost=None, speed=None, coolant=None):
        c = self.c
        if rpm is not None and rpm == rpm: c.e.crank(max(400.0, rpm), cc=(15,), bits=(15,))
        if wped is not None and wped == wped: c.set_pedal(self.pm.duty(wped))
        if maf is not None and maf == maf: self.maf_target = maf
        if boost is not None and boost == boost: self.boost = boost
        if speed is not None and speed == speed and abs(c.speed - speed) > 0.5: c.speed = speed
        if coolant is not None and coolant == coolant: c.coolant_c = coolant
    def run_to(self, t):
        e = self.c.e
        n = int((t - e.states / 40e6) / STEP_S)
        if n > 0: self.c.run(n * 20000, chunk=20000, hook=self.hook)
    def sample(self):
        e = self.c.e
        out = {k: rd(e, k) for _, k in OUT}
        out['rpm'] = R(e, 0xF410) * 0.25; out['wped'] = rd(e, 'wped'); out['mshfm'] = rd(e, 'mshfm')
        out['pvdkds'] = rd(e, 'pvdkds')
        return out


def replay(flash, log, pedalmap=None, log_every=1, progress=None):
    hdr, col, data, idx, t = read_log(log)
    rp = Replayer(flash, pedalmap); e = rp.c.e
    t0 = e.states / 40e6 - t[0] + 0.05
    res = []
    for i, r in enumerate(data):
        g = lambda k: r[idx[k]] if idx[k] is not None else None
        rp.apply(g('rpm'), g('pedal'), g('maf'), g('boost'), g('speed'), g('coolant'))
        rp.run_to(t0 + t[i])
        if i % log_every == 0:
            s = rp.sample(); s['t'] = t[i]
            for name, k in OUT:
                j = next((col[a] for a in ALIAS[name] if a in col), None)
                s['log_' + k] = r[j] if j is not None else math.nan
            res.append(s)
        if progress and i % 50 == 0: progress(i, len(data))
    return res


def stats(res):
    lines = ['%-8s %8s %8s %8s %8s  %s' % ('channel', 'n', 'mean d', 'mean|d|', 'corr', 'largest difference')]
    for name, k in OUT:
        pairs = [(r[k], r['log_' + k], r) for r in res if r['log_' + k] == r['log_' + k]]
        if len(pairs) < 3: continue
        d = [a - b for a, b, _ in pairs]
        ma = sum(a for a, _, _ in pairs) / len(pairs); mb = sum(b for _, b, _ in pairs) / len(pairs)
        sa = math.sqrt(sum((a - ma) ** 2 for a, _, _ in pairs)); sb = math.sqrt(sum((b - mb) ** 2 for _, b, _ in pairs))
        corr = sum((a - ma) * (b - mb) for a, b, _ in pairs) / (sa * sb) if sa * sb else float('nan')
        w = max(pairs, key=lambda p: abs(p[0] - p[1]))
        lines.append('%-8s %8d %8.2f %8.2f %8.3f  t=%.1f s rpm %.0f: emu %.2f log %.2f' % (
            k, len(pairs), sum(d) / len(d), sum(abs(x) for x in d) / len(d), corr, w[2]['t'], w[2]['rpm'], w[0], w[1]))
    return '\n'.join(lines)


def vs_table(r1, r2, n1, n2, band=500):
    """Same log, two bins: per rpm band, the mean of each output on each bin."""
    keys = ['rlsol', 'plsol', 'ldtvm', 'zwout', 'lamsbg', 'te', 'rlmax', 'wdkba']
    lines = ['Same log on two bins: %s | %s (inputs held to the log: rpm, pedal, airflow, boost, speed)' % (n1, n2), '',
             ' rpm   n  ' + ' '.join('%-15s' % k for k in keys)]
    bands = sorted({int(x['rpm'] // band) * band for x in r1})
    for b in bands:
        i = [k for k, x in enumerate(r1) if b <= x['rpm'] < b + band]
        if not i: continue
        cells = []
        for k in keys:
            m1 = sum(r1[j][k] for j in i) / len(i); m2 = sum(r2[j][k] for j in i) / len(i)
            f = '%.2f' if k in ('lamsbg', 'te') else '%.0f'
            cells.append('%-15s' % ((f + ' ' + f) % (m1, m2)))
        lines.append('%5d %3d  %s' % (b, len(i), ' '.join(cells)))
    return '\n'.join(lines)


def make_log(flash, path, dt=0.1):
    """Synthetic 'car' log: a virtual 3rd-gear pull, sampled every dt, in Antler-like columns."""
    c = Car(flash); eng = Engine(c); veh = Vehicle(c, eng); e = c.e
    c.start(900, hook=eng); veh.start(1800); c.set_pedal(0.15); c.run(4_000_000, hook=veh)
    t0 = e.states / 40e6; rows = []; step = int(dt / STEP_S) * 20000
    phase = [(1.5, 0.15), (99, 0.6)]
    while True:
        t = e.states / 40e6 - t0
        c.set_pedal(0.15 if t < 1.5 else 0.6)
        rows.append([round(t, 3), R(e, 0xF410) * 0.25, rd(e, 'wped'), rd(e, 'mshfm'), rd(e, 'pvdkds'), veh.v,
                     90.0] + [rd(e, k) for _, k in OUT])
        if R(e, 0xF410) * 0.25 > 6300 or t > 30: break
        c.run(step, hook=veh)
    with open(path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['time', 'nmot_w', 'wped_w', 'mshfm_w', 'pvdkds_w', 'vfzg_w', 'tmotlin'] + [n for n, _ in OUT])
        for r in rows: w.writerow(['%.4g' % x for x in r])
    return len(rows)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('log', nargs='?'); ap.add_argument('--bin'); ap.add_argument('--out'); ap.add_argument('--report')
    ap.add_argument('--make-log'); ap.add_argument('--vs', help='second bin: replay the log on both and compare')
    a = ap.parse_args()
    flash = open(a.bin or catalog.B('50GPHJ'), 'rb').read()
    if a.make_log:
        print('rows', make_log(flash, a.make_log)); sys.exit()
    res = replay(flash, a.log, progress=lambda i, n: print('%d/%d' % (i, n), file=sys.stderr, flush=True))
    if a.vs:
        res2 = replay(open(a.vs, 'rb').read(), a.log)
        print(vs_table(res, res2, os.path.basename(a.bin or '50GPHJ stock'), os.path.basename(a.vs)))
        if a.report: open(a.report, 'w').write(vs_table(res, res2, os.path.basename(a.bin or 'stock'), os.path.basename(a.vs)) + '\n')
        sys.exit()
    txt = 'Replay of %s on %s (%d rows)\n\n%s\n' % (os.path.basename(a.log), os.path.basename(a.bin or '50GPHJ stock'),
                                                    len(res), stats(res))
    print(txt)
    if a.report: open(a.report, 'w').write(txt)
    if a.out:
        keys = ['t', 'rpm', 'wped', 'mshfm', 'pvdkds'] + [x for _, k in OUT for x in (k, 'log_' + k)]
        with open(a.out, 'w', newline='') as f:
            w = csv.writer(f); w.writerow(keys)
            for r in res: w.writerow(['%.4g' % r[k] for k in keys])
