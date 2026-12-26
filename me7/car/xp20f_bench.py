"""xp20f_bench.py: 20FWHJ XP (Extended Pressure (XP)\\xp_me70_build.py) in the virtual car, US T5 bin.
   python car/xp20f_bench.py <scenario> <out.json>
scenarios (bin built here from the stock US T5 read; checksums are not corrected, the bench does not check them):
   stock / xp        stock calibration and the bin's own 2.5-bar pair, turbo sized to the software's request
   stock4 / xp4      test calibration (rlmax curve 0x1BF2E -> 250 % (XP_RLMAX), KFMIRL 0x1195E x 1.8, injector dP curve
                     0x1EAAE axis x 2 (XP_DPAXIS)), 4-bar pair
                     56000 / 1600 in DSVDGRAD / DSVDOFS (the bench's ch14 sensor follows the pair in the flash), bench turbo
                     boost_max 2.0 (XP_BMAX), 85 % pedal, pull to 3600 rpm (XP_RPM_END). Past ~3600 rpm this test cal's
                     request falls (rlsol 208 -> 175 %) faster than the stock wastegate pilot lets the oversized bench
                     turbo follow: overboost (SFPLDO) with the stock code and with XP alike
   sd / sdxp         speed density (stock pair for the MAP sensor), stock calibration, without / with XP
   sd4 / sdxp4       speed density 4-bar MAP sensor + 4-bar boost sensor, test calibration, turbo and pedal as xp4
   sdxp4r            as sdxp4, but SD put on after XP and XP run again (the other order)
Drive (sd20f_bench's): start, 6 s idle, 2 s at 2000 rpm 15 % pedal, 60 % pedal (85 % in the 4-bar scenarios: 100 % is ADC 1023, out of range) in 3rd
to 6300 rpm (3600 in the 4-bar scenarios), pedal off 2 s."""
import os, sys, json, struct, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from carsim import Car, R, B
from engine import Engine, Vehicle
import me70, faults

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod); return mod
XPB = _load('xpb', r'D:\Foundation\Extended Pressure (XP)\xp_me70_build.py')
SDB = _load('sdb', r'D:\Foundation\Speed Density\source\sd_me70_build.py')
SENS = {'stock': (34624 / 64.0, -420 / 25.6), '4bar': (56000 / 64.0, 1600 / 25.6)}

def testcal(f):
    f = bytearray(f)
    a = 0x1BF2E; n = struct.unpack_from('<H', f, a)[0]
    for i in range(n): struct.pack_into('<H', f, a + 2 + 2 * n + 2 * i, int(float(os.environ.get('XP_RLMAX', 250)) / 0.0234375))
    a = 0x1195E; nx, ny = f[a], struct.unpack_from('<H', f, a + 2)[0]
    d = a + 4 + 2 * nx + 2 * ny
    for i in range(nx * ny):
        v = struct.unpack_from('<H', f, d + 2 * i)[0]; struct.pack_into('<H', f, d + 2 * i, min(0xFFFF, int(v * 1.8)))
    # injector dP correction curve 0x1EAAE (use_KRKTE_2 -> effective KRKTE byte 0x3046CE): its axis ends at dP -1200 hPa,
    # so the stock curve is flat from ~2200 hPa absolute whatever dP does. Axis x XP_DPAXIS (2: -2400 .. +1600 hPa) so the
    # effective KRKTE can show whether dP still moves past 2560
    k = float(os.environ.get('XP_DPAXIS', 2.0)); n = struct.unpack_from('<H', f, 0x1EAAE)[0]
    for i in range(n):
        v = struct.unpack_from('<h', f, 0x1EAB0 + 2 * i)[0]; struct.pack_into('<h', f, 0x1EAB0 + 2 * i, max(-32768, min(32767, int(v * k))))
    return bytes(f)

def make(sc):
    src = me70.t5(); q = lambda *a: None
    cal4 = sc.endswith('4') or sc.endswith('4r')
    if cal4: src = testcal(src)
    if sc in ('stock', 'xp', 'stock4', 'xp4'):
        if sc == 'stock4': src = bytearray(src); struct.pack_into('<Hh', src, 0x15474, 56000, 1600); src = bytes(src)
        f = XPB.build(src, '4bar' if cal4 else 'stock', log=q) if sc.startswith('xp') else src
        return f, None, BMAX4 if cal4 else None
    if sc in ('sd', 'sdxp'):
        f = SDB.build(src, 'stock', log=q)
        return (XPB.build(f, 'stock', log=q) if sc == 'sdxp' else f), 'stock', None
    if sc == 'sd4':
        f = SDB.build(src, '4bar', log=q); f = bytearray(f); struct.pack_into('<Hh', f, 0x15474, 56000, 1600)
        return bytes(f), '4bar', BMAX4
    if sc == 'sdxp4': return XPB.build(SDB.build(src, '4bar', log=q), '4bar', log=q), '4bar', BMAX4
    if sc == 'sdxp4r':
        x = XPB.build(src, '4bar', log=q); s = SDB.build(x, '4bar', log=q); return XPB.build(s, 'stock', log=q), '4bar', BMAX4
    raise SystemExit('unknown scenario ' + sc)

KEYS = ('nmot', 'wped', 'wdkba', 'rlsol', 'rl', 'ps', 'mshfm', 'plsol_w', 'pvdkds', 'ldtvm', 'zwout', 'uhfm', 'msdk', 'ti',
        'miist', 'lamsbg', 'fr', 'lamsoni', 'rlmax', 'udsl')
XW = dict(pssol5=0x302F40, plsol5=0x302F42, ps5=0x302F44, pvd5=0x302F46, pvdk5=0x302F48)
BMAX4 = float(os.environ.get('XP_BMAX', 2.0))
S16 = lambda v: v - 65536 if v >= 32768 else v

def drive(flash, sensor, boost_max, every=600_000, pedal=0.6, rpm_end=6300):
    c = Car(flash); eng = Engine(c, boost_max=boost_max); veh = Vehicle(c, eng); e = c.e
    # the bench's self-check of its boost feed (Car.check_boost) chases PVDKDS_W, which XP leaves capped at 2550 hPa
    # (and the stock code caps): past the cap it raised pfix up to 13 % and fed the ECU that much too high (overboost,
    # SFPLDO). The 20FWHJ feed is exact from the flash pair (carsim.pvdk_raw), so the check is off here: pfix stays 1.
    c._pv_addr = None
    if sensor: eng.map_sensor = SENS[sensor]
    hz = lambda: e.states / e.clock_hz(); rows = []
    def sample(tag):
        d = dict(tag=tag, t=round(hz(), 3), ps_true=round(eng.ps, 1), pvdk=round(eng.pvdk, 1), resets=len(e.srst_reasons()),
                 step=S16(R(e, 0x301118)), state=R(e, 0x30111C), ceil=R(e, 0x30111E), pred=R(e, 0x30140A), pred2=R(e, 0x30140C),
                 rlp=R(e, 0x301410) * 0.0234375, lde=S16(B(e, 0x300705) | (0xFF00 if B(e, 0x300705) & 0x80 else 0)) * 10,
                 plsolb=B(e, 0x30089B) * 10, pvdkdsb=B(e, 0x3008D1) * 10, ovb=B(e, 0x300713) * 10, pssol_w=R(e, 0x301FF6) / 25.6,
                 kfldimx_ax=R(e, 0x30108C) / 25.6, ratio_ms=R(e, 0x301F9E) / 32768, ratio_pv=R(e, 0x301FA0) / 32768,
                 pvdkc=R(e, 0x301FA2) / 25.6, dp=S16(R(e, 0x30496A)) / 12.8, krkte_f=B(e, 0x3046CE), krkte=R(e, 0x301282),
                 **{k: R(e, a) / 12.8 for k, a in XW.items()}, **{k: round(me70.rd(e, k), 4) for k in KEYS})
        rows.append(d)
    c.start(900, hook=eng)
    for i in range(10): c.run(4_800_000, hook=eng); sample('idle')
    veh.start(2000); c.set_pedal(0.15)
    for i in range(4): c.run(4_000_000, hook=veh); sample('cruise')
    c.set_pedal(pedal)
    while veh.v * veh.k < rpm_end and len(rows) < 400:
        c.run(every, hook=veh); sample('pull')
    c.set_pedal(0.0)
    for i in range(4): c.run(4_000_000, hook=veh); sample('lift')
    st = sorted(faults.stored(c, '20FWHJ'))
    act = {k: hex(v[0]) for k, v in faults.active(c, '20FWHJ').items() if v[0] not in (0x2000, 0x2002)}
    return rows, st, act, [(hex(x), hex(y)) for x, y, z in e.srst_reasons()]

if __name__ == '__main__':
    sc, out = sys.argv[1], sys.argv[2]
    f, sensor, bmax = make(sc)
    rows, st, act, rs = drive(f, sensor, bmax, pedal=0.85 if bmax else 0.6,
                              rpm_end=float(os.environ.get('XP_RPM_END', 3600 if bmax else 6300)))
    json.dump(dict(scenario=sc, rows=rows, stored=st, active=act, resets=rs), open(out, 'w'))
    print(sc, 'resets', rs, 'stored', st, 'active', act)
    for r in rows[::2]:
        print('%-6s t %6.2f rpm %5.0f true %5.0f ps %5.0f ps5 %5.0f pvdk %5.0f pvdkds %5.0f pvd5 %5.0f plsol %5.0f plsol5 %5.0f lde %5d '
              'rl %6.1f rlsol %6.1f rlp %6.1f ldtvm %5.1f zw %5.1f ti %5.0f dp %6.0f krkte %5d' % (
            r['tag'], r['t'], r['nmot'], r['ps_true'], r['ps'], r['ps5'], r['pvdk'], r['pvdkds'], r['pvd5'], r['plsol_w'], r['plsol5'],
            r['lde'], r['rl'], r['rlsol'], r['rlp'], r['ldtvm'], r['zwout'], r['ti'], r['dp'], r['krkte']))
