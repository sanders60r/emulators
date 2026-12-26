"""WOT pull in 3rd gear with the virtual car: prints what the ECU requests and does."""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle
from wot import rd
def pull(flash, rpm0=2000, rpm1=6300, log_every=600_000):
    c = Car(flash); eng = Engine(c); veh = Vehicle(c, eng)
    c.start(900, hook=eng)
    veh.start(rpm0); c.set_pedal(0.15); c.run(4_000_000, hook=veh)     # cruise in gear
    c.set_pedal(0.6); rows = []
    while veh.v * veh.k < rpm1 and len(rows) < 400:
        c.run(log_every, hook=veh); e = c.e
        rows.append(dict(t=e.states / 40e6, rpm=rd(e, 'wped') and R(e, e.A['NMOT_W']) * 0.25, kmh=veh.v, wped=rd(e, 'wped'),
                         rlsol=rd(e, 'rlsol'), rl=rd(e, 'rl'), plsol=rd(e, 'plsol'), pvdk=eng.pvdk, ldtvm=rd(e, 'ldtvm'),
                         zwout=rd(e, 'zwout'), lamsbg=rd(e, 'lamsbg'), wdkba=rd(e, 'wdkba'), resets=len(e.srst_reasons())))
    return rows
if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else catalog.B('50GPHJ')
    rows = pull(open(path, 'rb').read())
    keys = ['t', 'rpm', 'kmh', 'wped', 'wdkba', 'rlsol', 'rl', 'plsol', 'pvdk', 'ldtvm', 'zwout', 'lamsbg', 'resets']
    print(' '.join('%7s' % k for k in keys))
    for r in rows: print(' '.join('%7.4g' % r[k] for k in keys), flush=True)
