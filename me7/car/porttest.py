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
    res = ['%05X' % a for a, _, _ in e.srst_reasons()][:6]
    log('%-8s clk %2d MHz  idle %s  pull (rpm, rl, rlsol, plsol, pvdk) %s  resets %s  faults %s' % (
        sw, e.clock_hz() / 1e6, idle, rows, res or 'none', bad or 'none'))
    return c, bad, res

if __name__ == '__main__':
    for sw in sys.argv[1:]:
        try: run(sw)
        except Exception as ex: print(sw, 'ERROR', repr(ex))
