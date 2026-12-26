"""sdbench.py: stock (MAF) against speed density (simulated MAP sensor on the MAF wire) on one 2005+ build, stock calibration.
   python sdbench.py <build key G6|G8|G10|H10|H9Z|Z8Z|Z6|H8|Z5> <stock.bin> <out.json>
Same drive both times (idle, part load, pull to 6200 at 60 % pedal). Checks: no resets, no new stored fault, the SD
manifold pressure equals the engine model's manifold pressure (the sensor is exact on the bench), load / injection
time against the MAF run, mshfm_w = ml_w, the HFM fault bits stay clear and the diagnosis-complete bits set."""
import sys, os, json, struct
HERE = os.path.dirname(os.path.abspath(__file__))
XPB = os.environ.get('XPBENCH', os.path.join(HERE, '..', '..', 'Extended Pressure (XP)', 'bench'))
sys.path.insert(0, XPB); sys.path.insert(0, HERE)
import pullx
from carsim import *
from engine import Engine, Vehicle
import sdport as SD

def map_sensor(G, O):
    class SDEngine(Engine):
        def __call__(s, car):
            super().__call__(car)
            raw = ((s.ps / 0.078125) - O) * 65536 / G / 64
            car.e.adc(0, int(max(0, min(1023, round(raw)))))
    return SDEngine

def run(f, V, P, eng_cls, b, every=900_000):
    """idle, then straight into the pull (the bench engine's part-throttle manifold pressure is far below what the ECU's
    throttle model expects, which trips the torque monitor on any MAP-fed file, the released 50GPHJ one included)"""
    c = Car(bytes(f)); eng = eng_cls(c, boost_max=None); veh = Vehicle(c, eng)
    c.start(900, hook=eng); rows = []
    def sample(tag):
        e = c.e; d = {k: round(pullx.rd(e, *v), 2) for k, v in V.items()}
        d['ml'] = round(e.cpu.phys_read16(P['ml']) * 0.1, 1); d['mraw'] = round(e.cpu.phys_read16(P['mshfm']) * 0.1, 1)
        d['ps_true'] = round(eng.ps, 1); d['tag'] = tag; rows.append(d)
    for _ in range(6): c.run(every, hook=eng); sample('idle')
    veh.start(2500); c.set_pedal(0.6)
    while veh.v * veh.k < 6200 and len(rows) < 130: c.run(every, hook=veh); sample('pull')
    c.set_pedal(0.0); c.run(3_000_000, hook=veh)
    flags = {'%04X' % a: c.e.cpu.phys_read16(a) for a in sorted(set(0xFD00 + 2 * bo for _, _, _, bo in P['dhfm']))}
    return rows, pullx.stored_faults(c.e, b), [(hex(x), hex(y)) for x, y, z in c.e.srst_reasons()], flags

def sweep(f, P, G, O, margin=1600):
    """engine idling, the sensor voltage stepped: the model pressure must equal the sensor conversion, capped at the
    pre-throttle sensor + margin, and the raw HFM mass must equal ml_w"""
    raw = [0x80]
    class Fixed(Engine):
        def __call__(s, car):
            super().__call__(car); car.e.adc(0, raw[0])
    c = Car(bytes(f)); eng = Fixed(c, boost_max=None); c.start(900, hook=eng); out = []
    st = 0x300000 + (P['state'] & 0x3FFF)
    for u in (0x80, 0xA0, 0xC0, 0x100, 0x140, 0x180, 0x200, 0x280, 0x300):
        raw[0] = u; c.run(1_200_000, hook=eng); e = c.e
        v = ((u << 6) * G >> 16) + O; v = max(0, min(0xFFFF, v)); v = min(0xFFFF, 2 * v)
        cap = min(0xFFFF, e.cpu.phys_read16(P['pvdkds']) + margin)
        exp = min(v, cap); got = e.cpu.phys_read16(st)
        out.append(dict(u=u, expect=round(exp * 0.0390625, 1), state=round(got * 0.0390625, 1), capped=v > cap,
                        mraw=e.cpu.phys_read16(P['mshfm']), ml=e.cpu.phys_read16(P['ml'])))
    return out, [(hex(x), hex(y)) for x, y, z in c.e.srst_reasons()]

if __name__ == '__main__':
    b, path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    src = open(path, 'rb').read(); pullx.B_ = b
    P = SD.profile(src, cave=SD.OLDCAVE.get(SD.ident(src)), pid_csv=pullx.LIB + pullx.PIDCSV[b])
    V = pullx.varmap(src, b); V = {k: v for k, v in V.items() if k in ('rpm', 'rl', 'ps', 'pvdkds', 'te', 'mshfm', 'rlsol')}
    sd = SD.build(src, P)
    G, O = struct.unpack_from('<Hh', src, P['pvdk'])
    sw, swr = sweep(sd, P, G, O)
    r0, f0, s0, fl0 = run(src, V, P, Engine, b)
    r1, f1, s1, fl1 = run(sd, V, P, map_sensor(G, O), b)
    n = min(len(r0), len(r1)); res = {}
    def stat(key, rows0, rows1, sel=lambda r: True):
        d = [abs(a[key] - c[key]) for a, c in zip(rows0[:n], rows1[:n]) if sel(a)]
        return (round(sum(d) / len(d), 2), round(max(d), 2)) if d else (None, None)
    res['sweep: state - expected max (hPa)'] = round(max(abs(x['state'] - x['expect']) for x in sw), 1)
    res['sweep: steps capped at pvdkds + margin'] = sum(1 for x in sw if x['capped'])
    res['sweep: raw HFM mass - ml_w max (0.1 kg/h)'] = max(abs(x['mraw'] - x['ml']) for x in sw)
    res['sweep: range (hPa)'] = (min(x['state'] for x in sw), max(x['state'] for x in sw)); res['sweep resets'] = swr
    late = [r for r in r1[12:]]                      # after the first second of the pull (the gain-1/2 filter lags a fast rise)
    res['SD ps - true ps mean/max (hPa)'] = (round(sum(abs(r['ps'] - r['ps_true']) for r in r1) / len(r1), 1), round(max(abs(r['ps'] - r['ps_true']) for r in r1), 1))
    res['SD ps - true ps max after the first pull second (hPa)'] = round(max(abs(r['ps'] - r['ps_true']) for r in late), 1)
    res['MAF ps - true ps mean/max (hPa)'] = (round(sum(abs(r['ps'] - r['ps_true']) for r in r0) / len(r0), 1), round(max(abs(r['ps'] - r['ps_true']) for r in r0), 1))
    res['SD mshfm raw - ml max (kg/h)'] = round(max(abs(r['mraw'] - r['ml']) for r in r1), 1)
    res['idle ps SD / true'] = (r1[5]['ps'], r1[5]['ps_true'])
    res['peak rl SD / MAF'] = (max(r['rl'] for r in r1), max(r['rl'] for r in r0)); res['samples'] = (len(r0), len(r1))
    res['faults MAF'] = f0; res['faults SD'] = f1; res['new faults'] = sorted(set(f1) - set(f0)); res['resets'] = (s0, s1)
    bits = []
    for i, (q, stk, new, bo) in enumerate(P['dhfm'][:7]):
        a = '%04X' % (0xFD00 + 2 * bo); bit = int(stk, 16) >> 4; bits.append((a, bit, (fl1[a] >> bit) & 1, (fl0[a] >> bit) & 1))
    res['flag bits (word, bit, SD, MAF): 5 fault bits then 2 complete bits'] = bits
    res['fault bits clear, complete bits set'] = all(x[2] == 0 for x in bits[:5]) and all(x[2] == 1 for x in bits[5:])
    json.dump(dict(profile=P, result=res, maf=r0, sd=r1, sweep=sw), open(out, 'w'))
    print(b, os.path.basename(path)); [print('   %-62s %s' % (k, v)) for k, v in res.items()]
