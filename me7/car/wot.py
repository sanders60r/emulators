"""WOT sweep with a 'perfect engine': airflow follows the ECU's requested load and boost
follows the boost target, so the ECU's own requests and outputs can be read per rpm."""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
import addrs
CH = dict(rlsol=('RLSOL_W', 0.0234375), rl=('RL_W', 0.0234375), plsol=('PLSOL_W', 0.0390625), pvdkds=('PVDKDS_W', 0.0390625),
          ldtvm=('LDTVM', 0.390625, 'b'), zwout=('ZWOUT', 0.75, 's'), lamsbg=('LAMSBG_W', 0.000244140625), te=('TE_W', 0.0032),
          wped=('WPED_W', 0.001526), wdkba=('WDKBA_W', 0.0244140625), rlmax=('RLMAX_W', 0.0234375),
          msdk=('MSDK_W', 0.1), mshfm=('MSHFM_W', 0.1), mifa=('MIFA_W', 0.00152587890625))
def rd(e, k):
    name, sc, *t = CH[k]; t = t[0] if t else 'w'
    a = getattr(e, 'A', addrs.REF).get(name)
    if a is None: return float('nan')
    v = B(e, a) if t in 'bs' else R(e, a)
    if t == 's' and v > 127: v -= 256
    return v * sc
class PerfectEngine:
    """MAF ADC (ch0) servo: actual load -> requested load. Boost sensor -> boost target."""
    def __init__(s, car, k=0.02): s.c, s.k, s.maf = car, k, 0x0C0
    def __call__(s, car):
        e = car.e
        err = rd(e, 'msdk') - rd(e, 'mshfm')          # air through the throttle = the ECU's own throttle model
        s.maf = max(0x40, min(0x3F0, s.maf + s.k * err)); e.adc(0, int(s.maf))
        tgt = max(1013.0, rd(e, 'plsol'))
        if abs(tgt - car.pvdk) > 5:
            car.pvdk += 0.3 * (tgt - car.pvdk); car.feed()
def sweep(flash, rpms=(2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500, 6000), pedal=0.6):   # 0.6 duty = full pedal (wped 100 %)
    c = Car(flash); pe = PerfectEngine(c); c.start(1500, hook=pe); rows = []
    c.set_pedal(pedal)
    for rpm in rpms:
        c.e.crank(rpm, cc=(15,), bits=(15,)); c.run(6_000_000, hook=pe)
        rows.append(dict(rpm=rpm, **{k: round(rd(c.e, k), 3) for k in CH}, resets=len(c.e.srst_reasons())))
    return rows
if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else catalog.B('50GPHJ')
    rows = sweep(open(path, 'rb').read())
    keys = ['rpm', 'wped', 'mifa', 'wdkba', 'msdk', 'mshfm', 'rlsol', 'rl', 'rlmax', 'plsol', 'pvdkds', 'ldtvm', 'zwout', 'lamsbg', 'te', 'resets']
    print(' '.join('%7s' % k for k in keys))
    for r in rows: print(' '.join('%7.4g' % r[k] for k in keys), flush=True)
