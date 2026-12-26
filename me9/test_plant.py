"""Regression test for the ME9 air path (me9/air.py).

Unlike me7/VAG (which servo the air-mass meter) and Denso (which drives a
manifold-pressure sensor), the ME9 bench commands crankshaft speed externally,
so the right invariant is not "pedal raises load at a fixed rpm" but the thing
air.py actually guarantees: the measured air mass **mshfm_w follows the ECU's own
throttle model msdk_w**. Without it the HFM sits at a fixed idle voltage, the
throttle model and the meter disagree, and P010E300/G210/BB00 set torque
monitoring (see air.py). So this drives a varied rpm/pedal profile and checks:

  * the engine runs the profile without resetting,
  * the throttle model msdk_w spans a real range across the profile (the model
    responds to operating point), and the meter mshfm_w moves with it,
  * the meter tracks the model closely at every step (|mshfm-msdk|/msdk small),
    which is what keeps the monitoring paths quiet.

Needs an ME9 image in the archive (ME9_programs.md); SKIPs cleanly when none is
present or the chosen program has no msdk/mshfm logging.

    python test_plant.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# the air path and throttle are on by default; make that explicit so the test is
# not at the mercy of an env var left set in the shell.
for _v in ('ME9_THROTTLE', 'ME9_AIR'):
    os.environ[_v] = '1'

_NEEDED = ('msdk_w', 'fkmsdk_w', 'mshfm_w')


def _pick_program(E):
    """First archived program (P010E500 preferred) whose bin exists and whose
    logging carries the throttle-model + meter channels."""
    import chanmap
    avail = [(p, path) for p, path in E.programs() if path and os.path.exists(path)]
    avail.sort(key=lambda pp: pp[0] != 'P010E500')          # P010E500 first
    for prog, path in avail:
        try:
            C = chanmap.addresses(prog)
        except Exception:
            continue
        if all(k in C for k in _NEEDED):
            return prog, path
    return None, None


def main():
    try:
        import enginerun as E
        import chanmap  # noqa: F401  (import-checked; used by _pick_program)
    except Exception as e:                 # no C core / harness on a clean clone
        print('SKIP (me9 harness unavailable: %s)' % e)
        return 0

    prog, path = _pick_program(E)
    if prog is None:
        print('SKIP (no ME9 firmware image with msdk/mshfm logging)')
        return 0

    # vary rpm AND pedal so the throttle model (msdk_w) sweeps a real range
    prof = [(800, 0.10), (1500, 0.20), (2000, 0.30), (3000, 0.45),
            (4000, 0.60), (3000, 0.45), (1200, 0.15), (800, 0.10)]
    r = E.run(path, prog, prof, names=list(_NEEDED), can=E.can_hook('feed', prog))

    rows = [row for row in r['seconds'] if row.get('msdk_w') and row.get('mshfm_w') is not None]
    if not rows:
        print('SKIP (program %s produced no msdk/mshfm samples)' % prog)
        return 0

    msdk = [row['msdk_w'] for row in rows]
    mshfm = [row['mshfm_w'] for row in rows]
    errs = [abs(m - d) / d * 100.0 for d, m in zip(msdk, mshfm)]
    mean_err = sum(errs) / len(errs)
    msdk_ratio = max(msdk) / max(1, min(msdk))
    mshfm_span = max(mshfm) - min(mshfm)

    checks = []

    def check(name, ok, detail=''):
        checks.append(ok)
        print('  %-52s %s %s' % (name, 'OK' if ok else 'FAIL', detail))

    print('program', prog, '(%s)' % os.path.basename(path))
    print('  %-5s %-5s %8s %8s %7s' % ('rpm', 'ped', 'msdk_w', 'mshfm_w', 'err%'))
    for row, e in zip(rows, errs):
        print('  %-5d %-5.2f %8d %8d %7.1f' % (
            row.get('rpm_in', -1), row.get('pedal', -1), row['msdk_w'], row['mshfm_w'], e))

    check('engine ran the profile without resetting', not r['resets'],
          '' if not r['resets'] else '(%s)' % r['resets'])
    check('throttle model spans a real range (model responds)', msdk_ratio > 1.5,
          '(x%.2f: %d..%d)' % (msdk_ratio, min(msdk), max(msdk)))
    check('air meter moves with it (path engaged, not fixed)', mshfm_span > 150,
          '(span %d units)' % mshfm_span)
    check('meter tracks the throttle model at every step', max(errs) < 12.0,
          '(worst %.1f%%)' % max(errs))
    check('mean tracking error small', mean_err < 6.0, '(%.1f%%)' % mean_err)

    ok = all(checks)
    print('\nRESULT:', 'PASS' if ok else 'FAIL')
    if ok:
        print('PASS: ME9 air meter (mshfm_w) tracks the throttle model (msdk_w) across the profile (%s)' % prog)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
