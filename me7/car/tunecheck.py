"""Tune sanity check: run the same virtual WOT pull on a stock and a tuned 50GPHJ bin and
report what the tune makes the ECU do differently, with warnings for things that are
usually mistakes.

    python car/tunecheck.py TUNED.bin [--stock STOCK.bin] [--turbo 2.0] [--out report.txt]

The pull: 3rd gear, from 2000 rpm, pedal 100 %, to 6500 rpm or until the time runs out.
The virtual engine (car/engine.py) is a simple air model: the MAF is servoed until the
ECU reads the model airflow, so a MAF-scaling change in the tune is absorbed rather than
detected; the turbo makes at most --turbo bar of boost at 100 % wastegate duty.

What is checked (thresholds in CHECKS):
  - Level-2 monitoring checksums (static, 0x17C7C table)              FAIL
  - ECU resets during the run, with what tripped them                 FAIL
  - the pull does not reach the target rpm (torque cut, stall)       FAIL
  - load request cut while the pedal is flat, with the limiter that did it
  - requested boost (plsol) beyond the boost sensor's range           WARN
  - injector duty above 85 % (WARN) / 100 % (FAIL)
  - lambda target leaner than stock at the same rpm and higher load   WARN
  - boost overshoot above the request, beyond stock's own overshoot   WARN
  - fault paths that are set in the tune's run but not in stock's     WARN
"""
import sys, os, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle
from wot import rd
import faults

CHECKS = dict(duty_warn=85.0, duty_fail=100.0, lean_delta=0.03, overshoot=150.0, cut_frac=0.7)  # overshoot: vs stock, /1.5
# reset sites in the 50GPHJ code (the SRST instruction's address) -> what tripped it
RESET_SITES = {
    0x3685E: 'Level-2 monitoring self-test: flash ROM checksum mismatch (0x36BFC). The file\'s checksums '
             'are not right; a real ECU resets the same way. Correct the checksums before flashing',
    0x36814: 'Level-2 monitoring self-test (RAM/ROM test, 0x367C6 path)',
    0xDD60C: 'monitoring-module question/answer sequence (error counter 0x30335D >= 13). The bench ASIC '
             'follows the ECU\'s own check (since 26 Nov evening), so a slow 10 ms task no longer trips it; '
             'if it shows, the tune changes the monitoring timing or code',
}
LIMITERS = [  # (name, word, bit)
    ('rev limiter B_NMAX', 0xFD22, 1), ('vmax limiter', 0xFD22, 5), ('fuel cut B_SA', 0xFD22, 7),
    ('knock safety B_KRDWS', 0xFD42, 14)]


MON_CHECKSUMS = (0x17C7C, 0x17C8C, 0x17C9C)   # 50GPHJ: Level-2 monitoring ROM test regions (start, end, sum, ~sum)

# Per-software constants where they differ from 50GPHJ's (key: addrs '_software').
# 20FWHJ (ME7.0, 24 MHz): Level-2 ROM test table 0x17A1A / 0x17A2A (read at 0x35C78..0x35DFC);
# boost sensor DSVDGRAD 0x15474 (0x77F00, see VIRTUAL_CAR_20FWHJ.md), ambient sensor DSUGRAD
# 0x1F766 (UDSU_W -> 0x77DD0); B_SA FD26.7, B_KRDWS FD52.0 (PID table; no B_NMAX / vmax bit known).
PROFILES = {
    '20FWHJ': dict(mon=(0x17A1A, 0x17A2A),
                   punit=(('DSVDGRAD boost sensor gradient', 0x15474, 34624),
                          ('DSUGRAD ambient sensor gradient', 0x1F766, 16218)),
                   limiters=[('fuel cut B_SA', 0xFD26, 7), ('knock safety B_KRDWS', 0xFD52, 0)]),
}

def profile(flash):
    return PROFILES.get(addrs.for_flash(flash).get('_software') or '', {})


def monitor_checksums(flash):
    """[(start, end, ok)] for the regions the Level-2 ROM test (0x36AFA) sums word by word. A wrong sum
    makes the ECU reset over and over from key-on (0x3685E)."""
    import struct
    out = []
    for ent in profile(flash).get('mon', MON_CHECKSUMS):
        a, b, sm, cp = struct.unpack_from('<IIII', flash, ent)
        if not (a < b < len(flash)) or sm ^ cp != 0xFFFFFFFF: out.append((a, b, False)); continue
        tot = sum(struct.unpack_from('<%dH' % ((b - a + 1) // 2), flash, a)) & 0xFFFFFFFF
        out.append((a, b, tot == sm))
    return out


# 50GPHJ calibrations that carry the pressure unit (stock value at the stock unit). A 5120-type
# tune doubles the unit, so every one of them must be halved together; one left at stock reads
# double (05RStage4: DSUGRAD stock -> ambient sensor 2x -> SFPDSU / SFPPUR from key-on, boost
# control in its fallback).
PRESSURE_UNIT_CALS = (('PVDE boost substitute value', 0x171A0, 12967),
                      ('DSUGRAD ambient sensor gradient', 0x27286, 16218))

def pressure_unit_check(flash):
    import struct
    r = [(n, a, struct.unpack_from('<H', flash, a)[0] / v) for n, a, v in profile(flash).get('punit', PRESSURE_UNIT_CALS)]
    ks = {round(x * 4) / 4 for _, _, x in r}
    if len(ks) <= 1: return []
    return ['pressure unit conversion incomplete: ' + ', '.join(
        '%s (0x%05X) x%.2f of stock' % (n, a, x) for n, a, x in r) +
        ' - a 5120-type tune must scale them together; the one left out reads wrong on the car']

def boost_sensor_max(flash):
    """Boost (pvdk) the ECU reads at ADC full scale, mbar, from cal 0x171A2 gain / 0x171A4 offset."""
    import struct
    g = struct.unpack_from('<H', flash, 0x171A2)[0]; o = struct.unpack_from('<h', flash, 0x171A4)[0]
    # pvdk_raw() in carsim inverts the same line; evaluate it at raw 1023
    A = addrs.for_flash(flash)
    for mbar in range(1000, 6000, 10):
        if pvdk_raw(flash, mbar, A) >= 1023: return mbar
    return 6000


def run(flash, turbo=1.4, rpm0=2000, rpm1=6500, every=400_000, max_rows=600):
    c = Car(flash); eng = Engine(c, boost_max=turbo); veh = Vehicle(c, eng)
    c.start(900, hook=eng)
    veh.start(rpm0); c.set_pedal(0.15); c.run(4_000_000, hook=veh)
    c.set_pedal(0.6); rows = []; seen = {}
    e = c.e; t0 = e.states; lims = profile(flash).get('limiters', LIMITERS)
    while len(rows) < max_rows:
        c.run(every, hook=veh)
        rpm = R(e, e.A['NMOT_W']) * 0.25
        r = dict(t=(e.states - t0) / e.clock_hz(), rpm=rpm, kmh=veh.v, pvdk=eng.pvdk,
                 **{k: rd(e, k) for k in ('rlsol', 'rl', 'rlmax', 'plsol', 'lamsbg', 'zwout', 'ldtvm', 'te', 'wped')})
        r['plsol'] /= c.pscale          # ECU pressure unit: 5120-type tunes use 2x (Car.pscale 0.5)
        r['duty'] = r['te'] / (120000.0 / max(rpm, 1)) * 100
        r['lim'] = [n for n, a, b in lims if (R(e, a) >> b) & 1]
        r['resets'] = len(e.srst_reasons()); r['sites'] = sorted({a for a, _, _ in e.srst_reasons()})
        rows.append(r)
        for k, (v, d) in faults.active(c, c.A.get('_software') or '50GPHJ').items():
            if v not in (0x2000, 0x2002) and k not in seen: seen[k] = (v, rpm)
        if rpm >= rpm1: break
        if r['t'] > 25: break
    rows[0]['pscale'] = c.pscale
    return rows, seen


def at(rows, rpm):
    """the row nearest to rpm on the way up"""
    best = None
    for r in rows:
        if best is None or abs(r['rpm'] - rpm) < abs(best['rpm'] - rpm): best = r
        if r['rpm'] > rpm + 300: break
    return best


def check(stock_rows, stock_faults, rows, fl, flash, rpm1=6500):
    out = []
    W = lambda lvl, msg: out.append((lvl, msg))
    for a, b, ok in monitor_checksums(flash):
        if not ok: W('FAIL', 'monitoring checksum wrong for 0x%05X-0x%05X (Level-2 ROM test; the ECU resets '
                             'from key-on until it is corrected)' % (a, b))
    if rows[-1]['resets']:
        first = next(r for r in rows if r['resets'])
        for site in rows[-1]['sites']:
            lvl = 'WARN' if site == 0xDD60C else 'FAIL'
            W(lvl, 'ECU reset at 0x%05X (%d in total, first at %.0f rpm): %s' % (
                site, rows[-1]['resets'], first['rpm'], RESET_SITES.get(site, 'reason not known yet')))
    top = max(r['rpm'] for r in rows)
    if top < rpm1 - 100:
        last = rows[-1]
        why = 'time limit reached' if last['t'] > 24 else 'stopped'
        W('FAIL', 'pull did not reach %d rpm: %s at %.0f rpm' % (rpm1, why, top))
    slow = [r for r in rows if r['rpm'] > 3000 and r['rlsol'] > 100 and r['rl'] < 0.8 * r['rlsol']]
    if len(slow) > 3:
        r = slow[len(slow) // 2]
        W('WARN', 'actual load far below the request from %.0f rpm (e.g. %.0f rpm: rl %.0f %% vs rlsol %.0f %%, '
              'boost %.0f vs request %.0f mbar, wastegate %.0f %%)' % (slow[0]['rpm'], r['rpm'], r['rl'], r['rlsol'],
                                                                     r['pvdk'], r['plsol'], r['ldtvm']))
    # load cuts with the pedal flat
    peak = 0; cut_done = False
    for r in rows:
        peak = max(peak, r['rlsol'])
        if not cut_done and r['rpm'] > 2500 and peak > 50 and r['rlsol'] < CHECKS['cut_frac'] * peak and r['rpm'] < rpm1 - 300:
            s = at(stock_rows, r['rpm'])
            if s is None or s['rlsol'] >= CHECKS['cut_frac'] * peak * 0.9:
                W('FAIL', 'load request cut at %.0f rpm: rlsol %.0f %% after %.0f %% (limiters active: %s)'
                  % (r['rpm'], r['rlsol'], peak, ', '.join(r['lim']) or 'none of the known ones'))
                cut_done = True
    for name in sorted({n for r in rows for n in r['lim']}):
        first = next(r for r in rows if name in r['lim'])
        if name != 'rev limiter B_NMAX' or first['rpm'] < 6400:
            W('WARN', '%s active from %.0f rpm' % (name, first['rpm']))
    ps = rows[0].get('pscale', 1.0)
    if ps != 1.0:
        W('INFO', 'pressure unit x%.0f (5120-type tune for a 3-bar sensor): the bench boost sensor is scaled to match' % (1 / ps))
    for msg in pressure_unit_check(flash):
        W('WARN', msg)
    smax = boost_sensor_max(flash) / ps
    pmax = max(r['plsol'] for r in rows)
    if pmax > 0.97 * smax:
        W('WARN', 'boost request %.0f mbar is at or beyond the boost sensor range (%.0f mbar at full scale)' % (pmax, smax))
    dmax = max(rows, key=lambda r: r['duty'])
    if dmax['duty'] > CHECKS['duty_fail']:
        W('FAIL', 'injector duty %.0f %% at %.0f rpm (te %.2f ms)' % (dmax['duty'], dmax['rpm'], dmax['te']))
    elif dmax['duty'] > CHECKS['duty_warn']:
        W('WARN', 'injector duty %.0f %% at %.0f rpm (te %.2f ms)' % (dmax['duty'], dmax['rpm'], dmax['te']))
    lean = []
    for rpm in range(2500, rpm1, 250):
        r, s = at(rows, rpm), at(stock_rows, rpm)
        if r and s and r['rl'] > s['rl'] + 5 and r['lamsbg'] > s['lamsbg'] + CHECKS['lean_delta']:
            lean.append('%d rpm %.2f vs stock %.2f (load %.0f vs %.0f %%)' % (rpm, r['lamsbg'], s['lamsbg'], r['rl'], s['rl']))
    if lean: W('WARN', 'lambda target leaner than stock at higher load: ' + '; '.join(lean[:4]) + (' ...' if len(lean) > 4 else ''))
    def ov(rr, rpm):
        r = at(rr, rpm); return r['pvdk'] - r['plsol'] if r else 0
    over = [(rpm, ov(rows, rpm), ov(stock_rows, rpm)) for rpm in range(2500, rpm1, 250)]
    over = [o for o in over if o[1] > o[2] + CHECKS['overshoot'] / 1.5 and o[1] > 100]
    if over:
        o = max(over, key=lambda o: o[1] - o[2])
        W('WARN', 'boost %.0f mbar over the request at %.0f rpm (stock: %+.0f): the boost control does not hold '
              'the new request' % (o[1], o[0], o[2]))
    under = [r for r in rows if r['ldtvm'] > 94 and r['plsol'] > r['pvdk'] + 150 and r['rpm'] > 3000]
    if under:
        W('INFO', 'wastegate at 95 %% and boost %.0f mbar under the request from %.0f rpm: the request is above what '
              'the model turbo makes (--turbo)' % (under[0]['plsol'] - under[0]['pvdk'], under[0]['rpm']))
    new = {k: v for k, v in fl.items() if k not in stock_faults}
    for k, (v, rpm) in sorted(new.items(), key=lambda kv: kv[1][1]):
        W('WARN', 'fault %s = 0x%04X from %.0f rpm (not set in the stock run)' % (k, v, rpm))
    if not [o for o in out if o[0] in ('WARN', 'FAIL')]: W('OK', 'nothing found')
    return out


def table(stock_rows, rows, rpm1=6500):
    keys = [('rlsol', '%4.0f'), ('rl', '%4.0f'), ('plsol', '%5.0f'), ('pvdk', '%5.0f'), ('lamsbg', '%4.2f'),
            ('zwout', '%5.1f'), ('duty', '%4.0f'), ('ldtvm', '%4.0f')]
    hdr = ' rpm  ' + ' '.join('%-13s' % k for k, _ in keys)
    lines = [hdr, ' ' * 6 + ' '.join('%-13s' % 'stock  tune' for _ in keys)]
    for rpm in range(2500, rpm1 + 1, 500):
        s, r = at(stock_rows, rpm), at(rows, rpm)
        cells = []
        for k, f in keys:
            sv = (f % s[k]) if s and abs(s['rpm'] - rpm) < 250 else '-'
            tv = (f % r[k]) if r and abs(r['rpm'] - rpm) < 250 else '-'
            cells.append('%-13s' % ('%s %s' % (sv.strip(), tv.strip())))
        lines.append('%5d ' % rpm + ' '.join(cells))
    return '\n'.join(lines)


def report(tuned_path, stock_path=None, turbo=1.4, stock_cache={}):
    stock_path = stock_path or catalog.B('50GPHJ')
    key = (stock_path, turbo)
    if key not in stock_cache:
        stock_cache[key] = run(open(stock_path, 'rb').read(), turbo)
    srows, sfl = stock_cache[key]
    flash = open(tuned_path, 'rb').read()
    rows, fl = run(flash, turbo)
    res = check(srows, sfl, rows, fl, flash)
    txt = ['Tune check: %s' % os.path.basename(tuned_path), 'Stock: %s' % os.path.basename(stock_path),
           'Virtual car: 3rd gear WOT from 2000 rpm, model turbo max %.1f bar' % turbo, '']
    txt += ['%-4s %s' % r for r in res] + ['', table(srows, rows)]
    return '\n'.join(txt), res


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bins', nargs='+'); ap.add_argument('--stock'); ap.add_argument('--turbo', type=float, default=1.4)
    ap.add_argument('--out')
    a = ap.parse_args()
    outs = []
    for b in a.bins:
        t, _ = report(b, a.stock, a.turbo); print(t + '\n', flush=True); outs.append(t)
    if a.out: open(a.out, 'w').write('\n\n'.join(outs) + '\n')
