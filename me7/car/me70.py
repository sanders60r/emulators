"""20FWHJ (ME7.0, 24 MHz, ETM on CAN) helpers for the virtual car: the US S60 T5 bin, and a
status line of the variables the SD / XP port hooks (addresses: VIRTUAL_CAR_20FWHJ.md)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import R, B
import paths
# catalog.B('20FWHJ') is the 81FWOVD0 B5244LT EU dataset; the same code with the US S60 T5
# (B5234T3) calibration is this file (differs in the calibration area and 33 code bytes).
T5_US = paths.FOUNDATION + '/Launch Control & Anti-Lag/20FWHJ XXXXXXX XXXX Man FWD S60 T5 US.bin'

def t5():
    return open(T5_US, 'rb').read()

# name: (address, kind, scale) - 'w' word, 'b' byte, 's' signed byte, 'S' signed word
V = dict(nmot=(0xF850, 'w', 0.25), rl=(0xF82C, 'w', 0.0234375), ps=(0xF82A, 'w', 1 / 25.6),
         pvdkds=(0x3022EA, 'w', 0.0390625), pu=(0x304A90, 'w', 1 / 25.6), mshfm=(0xF818, 'w', 0.1),
         uhfm=(0x3001EC, 'w', 1.0), udsl=(0x3001F6, 'w', 1.0), tmot=(0x300813, 'b', 0.75, -48),
         tans=(0x300812, 'b', 0.75, -48), wdkba=(0x3006CE, 'b', 100 / 256.), wped=(0x300588, 'b', 100 / 256.),
         wdks=(0x30200A, 'w', 100 / 65536.), msdk=(0x301F90, 'w', 0.1), ldtvm=(0x300711, 'b', 0.390625),
         plsol=(0x30089B, 'b', 10.0), lamsoni=(0x300EF6, 'w', 1 / 4096.), fr=(0x300FA0, 'w', 1 / 32768.),
         lamsbg=(0x30122C, 'w', 1 / 4096.), zwout=(0xF807, 's', 0.75), etms=(0x3006BF, 'b', 1),
         ti=(0x30128E, 'w', 1.0), mifa=(0x300B24, 'w', 0.00152587890625),
         plsol_w=(0x301FF2, 'w', 0.0390625), rlsol=(0x300BD8, 'w', 0.0234375),
         rlmax=(0x3010AC, 'w', 0.0234375), wped_w=(0x300A4C, 'w', 100 / 65536.),
         miist=(0x300B90, 'w', 0.00152587890625), nsol=(0x300601, 'b', 10.0))

def rd(e, k):
    a, t, sc, *o = V[k]
    v = B(e, a) if t in 'bs' else R(e, a)
    if t == 's' and v > 127: v -= 256
    if t == 'S' and v > 32767: v -= 65536
    return v * sc + (o[0] if o else 0)

def line(e, keys=None):
    keys = keys or list(V)
    return ' '.join('%s %.4g' % (k, rd(e, k)) for k in keys)


def pull(flash=None, rpm0=2000, rpm1=6300, pedal=0.6, boost_max=None, every=600_000, idle_s=6.0):
    """WOT pull in 3rd gear on 20FWHJ (car/pull.py's, with 20FWHJ's variables): idle `idle_s`
    seconds first (the bench learns the ECU's load-to-kg/h ratio, Engine.fups), 2 s of cruise
    at rpm0, then `pedal` (0.6 = full) until rpm1. boost_max: model turbo bar at 100 % wastegate
    duty (None = sized to the software's own request; give e.g. 2.0 for an XP test above 2560 hPa).
    Returns rows of the status variables plus pvdk (bench boost), t (s), kmh, resets."""
    from carsim import Car
    from engine import Engine, Vehicle
    c = Car(flash or t5()); eng = Engine(c, boost_max=boost_max); veh = Vehicle(c, eng); e = c.e
    hz = lambda: e.states / e.clock_hz()
    c.start(900, hook=eng); c.run(int(idle_s * 8_000_000), hook=eng)
    veh.start(rpm0); c.set_pedal(0.15); c.run(16_000_000, hook=veh)
    c.set_pedal(pedal); t0 = hz(); rows = []
    keys = ('nmot', 'wped', 'wdks', 'wdkba', 'rlsol', 'rl', 'ps', 'mshfm', 'plsol_w', 'pvdkds', 'ldtvm',
            'zwout', 'lamsbg', 'mifa')
    while veh.v * veh.k < rpm1 and len(rows) < 400:
        c.run(every, hook=veh)
        rows.append(dict(t=hz() - t0, kmh=veh.v, pvdk=eng.pvdk, resets=len(e.srst_reasons()),
                         **{k: rd(e, k) for k in keys}))
    return rows, c


if __name__ == '__main__':
    import faults
    rows, c = pull(boost_max=float(sys.argv[1]) if len(sys.argv) > 1 else None)
    keys = ['t', 'nmot', 'wdkba', 'rlsol', 'rl', 'ps', 'plsol_w', 'pvdkds', 'pvdk', 'ldtvm', 'zwout', 'resets']
    print(' '.join('%7s' % k for k in keys))
    for r in rows[::3]: print(' '.join('%7.4g' % r[k] for k in keys), flush=True)
    print('stored', sorted(faults.stored(c, '20FWHJ')), 'active',
          {k: hex(v[0]) for k, v in faults.active(c, '20FWHJ').items() if v[0] not in (0x2000, 0x2002)})
