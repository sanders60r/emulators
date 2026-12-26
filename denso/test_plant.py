"""Regression test for the Denso mean-value air path (denso/plant.py).

Denso has no MAF: load comes from a manifold-pressure sensor (speed density). The
plant drives that sensor (AN2) from a throttle+rpm model, so the ECU's own load
(AirCharge / CalcLoad) follows the pedal. Checks:

  * idle sits at a believable manifold vacuum and modest load,
  * on a wide-open pull the relative load (CalcLoad) and the absolute air charge
    (AirCharge) both rise monotonically with the throttle,
  * the pedal has real authority (WOT load far above idle),
  * manifold pressure tracks the throttle,
  * the turbo engine reaches boost (AirCharge implies absolute load > 100%).

Needs the 1E10 (SI6) firmware image; SKIPs cleanly when it is absent. SI6-only:
the plant's engine constants are tuned to the B6304T, so this targets that build.

    python test_plant.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def main():
    variant = 'si6'                        # SI6 / B6304T only (constants are build-specific)
    try:
        import dcar
        import trace_export as T
        from plant import DensoPlant
        path, argv = T.IMAGES[variant]
    except Exception as e:                 # no C core / harness on a clean clone
        print('SKIP (denso harness unavailable: %s)' % e)
        return 0
    if not os.path.exists(path):
        print('SKIP (no firmware image) for %s' % variant)
        return 0

    car = dcar.DensoCar(path, argv, log=lambda *a: None)
    p = DensoPlant(car, variant='SI6')
    p.start()

    checks = []

    def check(name, ok, detail=''):
        checks.append(ok)
        print('  %-50s %s %s' % (name, 'OK' if ok else 'FAIL', detail))

    # --- idle -----------------------------------------------------------
    p.set_throttle(0.0)
    p.drive(2.0)
    s = p.sample()
    idle_map = s['Scm_InManiPres_Raw']
    idle_load = s['CalcLoad']
    check('engine idling', 600 <= s['Scm_Ne'] <= 900, '(%d rpm)' % s['Scm_Ne'])
    check('idle manifold in vacuum', 20 <= idle_map <= 55, '(%.0f kPa)' % idle_map)
    check('idle load modest', 8 <= idle_load <= 35, '(%.1f%%)' % idle_load)

    # --- wide-open pull -------------------------------------------------
    p.set_rpm(2500)
    p.drive(0.6)
    rows = []
    for frac in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        p.set_throttle(frac)
        p.drive(1.6)
        rows.append(p.sample())
    loads = [r['CalcLoad'] for r in rows]
    airs = [r['AirCharge'] for r in rows]
    maps = [r['Scm_InManiPres_Raw'] for r in rows]
    wot = rows[-1]

    load_mono = all(loads[i + 1] >= loads[i] - 3 for i in range(len(loads) - 1))
    air_mono = all(airs[i + 1] >= airs[i] - 0.05 for i in range(len(airs) - 1))
    map_mono = all(maps[i + 1] >= maps[i] - 3 for i in range(len(maps) - 1))
    check('relative load rises monotonically with throttle', load_mono,
          '(%s)' % ' '.join('%.0f' % x for x in loads))
    check('air charge rises monotonically with throttle', air_mono,
          '(%s)' % ' '.join('%.2f' % x for x in airs))
    check('manifold pressure tracks the throttle', map_mono,
          '(%s)' % ' '.join('%.0f' % x for x in maps))
    check('pedal authority: WOT load >> idle', wot['CalcLoad'] - idle_load > 50,
          '(%.0f%% vs %.0f%%)' % (wot['CalcLoad'], idle_load))
    # AirCharge * 56.1 = absolute load %; > 1.78 g/rev means boost (abs load > 100%)
    check('turbo reaches boost (abs load > 100%)', wot['AirCharge'] > 1.78,
          '(%.2f g/rev = %.0f%%)' % (wot['AirCharge'], wot['AirCharge'] * 56.1))

    ok = all(checks)
    print('\nRESULT:', 'PASS' if ok else 'FAIL')
    if ok:
        print('PASS: Denso air path gives a consistent, monotonic pedal->load response (%s)' % variant)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
