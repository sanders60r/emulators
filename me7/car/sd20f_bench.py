"""sd20f_bench.py: 20FWHJ speed density (Speed Density\\source\\sd_me70_build.py) in the virtual car, US T5 bin.
   python car/sd20f_bench.py <scenario> <out.json> [stock.bin]
scenarios: maf          stock bin, MAF servo (the reference)
           sd           SD with the stock pair, bench MAP sensor 541 hPa/V - 16.4 hPa (the bin's own 2.5-bar sensor)
           sd3 / sd4    SD with the 3-bar / 4-bar choice and the matching bench sensor
           sdcross      SD built for the 3-bar but a 4-bar sensor fitted (wrong choice: shows the error it makes)
           f0idle / f5idle    SD, sensor 0 V / 5 V from 3 s into the idle until the end
           f0boost / f5boost  SD, sensor 0 V / 5 V once the bench boost passes 1700 hPa in the pull
Drive (me70.pull's): start, 6 s idle, 2 s at 2000 rpm 15 % pedal, 60 % pedal in 3rd to 6300 rpm, then pedal off 2 s.
Since bbe6a9b the bench holds the lock bit clear and the ECU fuels: ti_b1 / miist are recorded. Lambda closed loop is
not active on this bench yet (fr stays 1.0), so trims are not tested."""
import os, sys, json, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from carsim import Car, R
from engine import Engine, Vehicle
import me70, faults
spec = importlib.util.spec_from_file_location('sdb', r'D:\Foundation\Speed Density\source\sd_me70_build.py')
SDB = importlib.util.module_from_spec(spec); spec.loader.exec_module(SDB)

SENS = {'stock': (34624 / 64.0, -420 / 25.6), '3bar': (42165 / 64.0, -1626 / 25.6), '4bar': (56000 / 64.0, 1600 / 25.6)}
SC = {'maf': (None, None, None), 'sd': ('stock', 'stock', None), 'sd3': ('3bar', '3bar', None), 'sd4': ('4bar', '4bar', None),
      'sdcross': ('3bar', '4bar', None), 'f0idle': ('stock', 'stock', ('idle', 0.0)), 'f5idle': ('stock', 'stock', ('idle', 5.0)),
      'f0boost': ('stock', 'stock', ('boost', 0.0)), 'f5boost': ('stock', 'stock', ('boost', 5.0))}
KEYS = ('nmot', 'wped', 'wdkba', 'rlsol', 'rl', 'ps', 'mshfm', 'plsol_w', 'pvdkds', 'ldtvm', 'zwout', 'uhfm', 'msdk', 'ti', 'miist', 'lamsbg', 'fr', 'lamsoni')

def drive(flash, sensor, fault, every=600_000):
    c = Car(flash); eng = Engine(c, boost_max=None); veh = Vehicle(c, eng); e = c.e
    if sensor: eng.map_sensor = SENS[sensor]
    hz = lambda: e.states / e.clock_hz(); rows = []
    def sample(tag):
        d = dict(tag=tag, t=round(hz(), 3), ps_true=round(eng.ps, 1), pvdk=round(eng.pvdk, 1), resets=len(e.srst_reasons()),
                 step=R(e, 0x301118), state=R(e, 0x30111C), pred=R(e, 0x30140A) / 25.6, ml=R(e, 0xF828) * 0.1,
                 ch0v=eng.ch0_volts, **{k: round(me70.rd(e, k), 3) for k in KEYS})
        if d['step'] > 32767: d['step'] -= 65536
        rows.append(d)
    c.start(900, hook=eng)
    for i in range(10):                                     # 6 s idle in 10 samples (0.6 s each at 8M instructions/s)
        if fault and fault[0] == 'idle' and i == 5: eng.ch0_volts = fault[1]
        c.run(4_800_000, hook=eng); sample('idle')
    veh.start(2000); c.set_pedal(0.15)
    for i in range(4): c.run(4_000_000, hook=veh); sample('cruise')
    c.set_pedal(0.6)
    while veh.v * veh.k < 6300 and len(rows) < 400:
        if fault and fault[0] == 'boost' and eng.pvdk > 1700 and eng.ch0_volts is None: eng.ch0_volts = fault[1]
        c.run(every, hook=veh); sample('pull')
    c.set_pedal(0.0)
    for i in range(4): c.run(4_000_000, hook=veh); sample('lift')
    st = sorted(faults.stored(c, '20FWHJ'))
    act = {k: hex(v[0]) for k, v in faults.active(c, '20FWHJ').items() if v[0] not in (0x2000, 0x2002)}
    return rows, st, act, [(hex(x), hex(y)) for x, y, z in e.srst_reasons()]

if __name__ == '__main__':
    sc, out = sys.argv[1], sys.argv[2]
    src = open(sys.argv[3], 'rb').read() if len(sys.argv) > 3 else me70.t5()
    build, sensor, fault = SC[sc]
    f = SDB.build(src, build, log=lambda *a: None) if build else src
    rows, st, act, rs = drive(f, sensor, fault)
    json.dump(dict(scenario=sc, rows=rows, stored=st, active=act, resets=rs), open(out, 'w'))
    print(sc, 'resets', rs, 'stored', st, 'active', act)
    for r in rows[::2]:
        print('%-6s t %6.2f rpm %5.0f ps %6.0f true %6.0f pvdkds %6.0f pvdk %6.0f rl %6.1f rlsol %6.1f step %6d pred %6.0f mshfm %6.1f ml %6.1f uhfm %4.0f zw %5.1f ti %5.0f mi %5.1f' % (
            r['tag'], r['t'], r['nmot'], r['ps'], r['ps_true'], r['pvdkds'], r['pvdk'], r['rl'], r['rlsol'], r['step'], r['pred'], r['mshfm'], r['ml'], r['uhfm'], r['zwout'], r['ti'], r['miist']))
