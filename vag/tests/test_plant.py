"""Regression test for the VAG mean-value air path (vag/car/plant.py).

Proves the plant gives the ECU a *consistent* throttle + air-mass + rpm triple,
which is the whole reason it exists: forcing the MAF alone makes the ECU
substitute a limp load, so load pegs and does not track the pedal. With the
plant servoing the MAF to its throttle-consistent model, we check:

  * idle sits at a believable ~2.8 g/s, low load, no boost,
  * on a wide-open pull the load rises monotonically with the throttle,
  * at a settled operating point the ECU's own air mass matches the model
    (the servo converged -> the MAF agrees with the throttle, no substitution),
  * the pedal has real authority (WOT load is far above idle),
  * boost builds with load on a turbo engine.

Needs a running firmware image; SKIPs cleanly when none is present.

    python tests/test_plant.py [sw]
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_VAG = os.path.dirname(_HERE)
for p in (os.path.join(_VAG, 'fastcore'), os.path.join(_VAG, 'car')):
    if p not in sys.path:
        sys.path.insert(0, p)

from vagcar import VagCar, find_bin
from plant import VagPlant, PAMB


def main():
    sw = sys.argv[1] if len(sys.argv) > 1 else '1037360101'
    if not find_bin(sw):
        print('SKIP (no firmware image) for %s' % sw)
        return 0

    c = VagCar(sw)
    c.start(idle_rpm=900)
    c.run(1.2)
    p = VagPlant(c)

    checks = []

    def check(name, ok, detail=''):
        checks.append(ok)
        print('  %-48s %s %s' % (name, 'OK' if ok else 'FAIL', detail))

    # --- idle -----------------------------------------------------------
    p.set_throttle(0.0)
    p.drive(2.2)
    s = p.sample()
    idle_rl = s.get('rl', -1)
    check('idle air ~2.8 g/s', 1.8 <= s['model_gs'] <= 3.8, '(%.2f g/s)' % s['model_gs'])
    check('idle MAF matches model', abs(s['model_gs'] - s.get('mshfm_w', 0)) < 0.8,
          '(mshfm %.2f)' % s.get('mshfm_w', -1))
    check('idle load low', 8 <= idle_rl <= 24, '(rl %.1f%%)' % idle_rl)
    # manifold must sit in real vacuum at idle; guards the throttle leak area
    # (too large a leak lets ps climb to ambient and idle load balloons)
    check('idle manifold in vacuum', s['ps'] < PAMB - 400, '(ps %.0f mbar)' % s['ps'])

    # --- wide-open pull at 4000 rpm -------------------------------------
    c.crank(4000)
    p.drive(0.6)
    rows = []
    for frac in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        p.set_throttle(frac)
        p.drive(1.8)
        rows.append(p.sample())
    rls = [r.get('rl', 0) for r in rows]
    wot = rows[-1]

    mono = all(rls[i + 1] >= rls[i] - 3 for i in range(len(rls) - 1))
    check('load rises monotonically with throttle', mono,
          '(%s)' % ' '.join('%.0f' % x for x in rls))
    err = abs(wot['model_gs'] - wot.get('mshfm_w', 0)) / max(1e-6, wot['model_gs'])
    check('MAF agrees with throttle model at WOT (no substitution)', err < 0.06,
          '(err %.1f%%)' % (100 * err))
    check('pedal authority: WOT load >> idle', wot.get('rl', 0) - idle_rl > 50,
          '(%.0f%% vs %.0f%%)' % (wot.get('rl', 0), idle_rl))
    check('boost builds under load', wot['pvdk'] > PAMB + 120, '(pvdk %.0f)' % wot['pvdk'])

    ok = all(checks)
    print('\nRESULT:', 'PASS' if ok else 'FAIL')
    if ok:
        print('PASS: VAG air path gives a consistent, monotonic pedal->load response (%s)' % sw)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
