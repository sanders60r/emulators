"""Run the virtual car on any ME7 software: start, idle, a WOT sweep; report resets and the fault
paths that are set (status other than 0x2002 'tested, no fault' or 0), from that software's
own PID table.    python car/porttest.py SW [SW ...]"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine
from wot import rd
import faults

def run(sw, log=print):
    f = open(catalog.B(sw), 'rb').read()
    c = Car(f); e = c.e; eng = Engine(c)
    c.start(900, hook=eng); c.run(6_000_000, hook=eng)
    idle = dict(rpm=R(e, c.A['NMOT_W']) * 0.25, tmot=B(e, c.A['TMOT']) * 0.75 - 48 if c.A.get('TMOT') else None,
                lam=round(rd(e, 'lamsbg'), 3), rl=round(rd(e, 'rl'), 1))
    c.set_pedal(0.6); rows = []
    for rpm in (2500, 4000, 5500):
        e.crank(rpm, cc=(15,), bits=(15,)); c.run(6_000_000, hook=eng)
        rows.append((rpm, round(rd(e, 'rl'), 1), round(rd(e, 'rlsol'), 1), round(rd(e, 'plsol')), round(rd(e, 'pvdkds'))))
    bad = {k: hex(v[0]) for k, v in faults.active(c, sw).items() if v[0] not in (0x2002, 0x2000)}
    stored = {k: hex(v[0]) for k, v in faults.stored(c, sw).items()}
    res = ['%05X' % a for a, _, _ in e.srst_reasons()][:6]
    log('%-8s clk %2d MHz  idle %s  pull (rpm, rl, rlsol, plsol, pvdk) %s  resets %s  faults %s' % (
        sw, e.clock_hz() / 1e6, idle, rows, res or 'none', bad or 'none'))

    # Air-path health gate: the reference must show the same pedal->load behaviour the
    # vag/denso/me9 plant tests assert, not merely boot without a reset. Bands are wide
    # (not byte-matched) so they hold across software versions; 50GPHJ sits mid-band.
    rl_pull = [r[1] for r in rows]
    checks = [
        ('no soft reset', not res, res or 'none'),
        ('idle rpm in 600..1100', 600 <= idle['rpm'] <= 1100, round(idle['rpm'], 0)),
        ('idle rl in 5..55%', 5 <= idle['rl'] <= 55, idle['rl']),
        ('load rises across the pull', all(rl_pull[i] <= rl_pull[i + 1] + 2 for i in range(len(rl_pull) - 1)), rl_pull),
        ('WOT load >40 above idle', rl_pull[-1] - idle['rl'] > 40, round(rl_pull[-1] - idle['rl'], 1)),
        ('no stored fault', not stored, stored or 'none'),
    ]
    fails = ['%s (%s)' % (name, val) for name, ok, val in checks if not ok]
    if fails:
        log('%-8s FAIL: %s' % (sw, '; '.join(fails)))
    return c, bad, res, fails

if __name__ == '__main__':
    rc = 0
    for sw in sys.argv[1:]:
        try:
            if run(sw)[3]:                          # run() already printed a FAIL line
                rc = 1
        except FileNotFoundError as ex:             # the bin for this sw is not on this machine
            print(sw, 'MISSING', repr(ex))
        except Exception as ex:                     # a genuine boot/harness crash is a failure
            print(sw, 'ERROR', repr(ex)); rc = 1
    sys.exit(rc)
