"""sdbenchq.py: speed density on a 2003-04 ("Q") build in the emulator, stock calibration.
   python sdbenchq.py <QK|QH|QG|QF> <stock.bin> <out.json>
Sensor sweep at idle (model pressure = sensor conversion, capped at the pre-throttle sensor + margin; raw HFM mass =
ml_w + MLOFS) and a pull with a simulated MAP sensor on the MAF wire (SD pressure against the bench engine's own)."""
import sys, os, json, struct, re, csv
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from carsim import *
from engine import Engine, Vehicle
import sdport as SD, sdportq as Q
import paths
LIB = paths.LIBRARY + '/-2004 identifiers/'
SW = dict(QK='50QKHJ', QH='50QHHJ', QG='50QGHJ', QF='50QFHJ')

def params(sw):
    s = open(LIB + sw + '/' + sw + '_Params.xml', encoding='latin-1').read(); d = {}
    for blk in re.findall(r'<ECUVariable>(.*?)</ECUVariable>', s, re.S):
        d.setdefault(re.search('<name>(.*?)</name>', blk).group(1), int(re.search('<address>(.*?)</address>', blk).group(1), 16))
    return d
def stored_faults(e, sw):
    out = {}
    for r in csv.reader(open(LIB + sw + '/' + sw + '_PID_RAM.csv', encoding='utf8', errors='ignore')):
        if len(r) > 3 and r[1].startswith('SFP') and r[3].startswith('0x'):
            a = int(r[3], 16)
            if 0x303000 <= a < 0x304000:
                v = e.cpu.phys_read16(a)
                if v & 0x1000: out[r[1]] = hex(v)
    return out
def map_sensor(G, O):
    class SDEngine(Engine):
        def __call__(s, car):
            super().__call__(car)
            car.e.adc(0, int(max(0, min(1023, round(((s.ps / 0.078125) - O) * 65536 / G / 64)))))
    return SDEngine

def sweep(f, P, G, O, mlofs, margin=1600):
    raw = [0x80]
    class Fixed(Engine):
        def __call__(s, car):
            super().__call__(car); car.e.adc(0, raw[0])
    c = Car(bytes(f)); eng = Fixed(c, boost_max=None); c.start(900, hook=eng); out = []
    st = 0x300000 + (P['state'] & 0x3FFF)
    for u in (0x80, 0xA0, 0xC0, 0x100, 0x140, 0x180, 0x200, 0x280, 0x300):
        raw[0] = u; c.run(1_200_000, hook=eng); e = c.e
        v = ((u << 6) * G >> 16) + O; v = max(0, min(0xFFFF, v)); v = min(0xFFFF, 2 * v)
        cap = min(0xFFFF, e.cpu.phys_read16(P['pvdkds']) + margin); exp = min(v, cap); got = e.cpu.phys_read16(st)
        out.append(dict(u=u, uhfm=e.cpu.phys_read16(0x300000 + (P['uhfm'] & 0x3FFF)), expect=round(exp * 0.0390625, 1), state=round(got * 0.0390625, 1), capped=v > cap,
                        mraw=e.cpu.phys_read16(0xF814), ml=e.cpu.phys_read16(P['ml']) + mlofs))
    return out, [(hex(x), hex(y)) for x, y, z in c.e.srst_reasons()]

def run(f, P, V, eng_cls, sw, every=900_000):
    c = Car(bytes(f)); eng = eng_cls(c, boost_max=None); veh = Vehicle(c, eng); c.start(900, hook=eng); rows = []
    def sample(tag):
        e = c.e; rows.append(dict(tag=tag, ps=round(e.cpu.phys_read16(V['ps_w']) * 0.0390625, 1), rl=round(e.cpu.phys_read16(V['rl_w']) * 0.0234375, 1),
                                  rpm=round(e.cpu.phys_read16(V['nmot_w']) * 0.25), ps_true=round(eng.ps, 1)))
    for _ in range(6): c.run(every, hook=eng); sample('idle')
    veh.start(2500); c.set_pedal(0.6)
    while veh.v * veh.k < 6200 and len(rows) < 130: c.run(every, hook=veh); sample('pull')
    c.set_pedal(0.0); c.run(3_000_000, hook=veh)
    fw = sorted(set(0xFD00 + 2 * bo for _, _, _, bo in P['dhfm']))
    return rows, stored_faults(c.e, sw), [(hex(x), hex(y)) for x, y, z in c.e.srst_reasons()], {'%04X' % a: c.e.cpu.phys_read16(a) for a in fw}

if __name__ == '__main__':
    b, path, out = sys.argv[1], sys.argv[2], sys.argv[3]; sw = SW[b]
    src = open(path, 'rb').read(); P = Q.profile(src, pid_csv=LIB + sw + '/' + sw + '_PID_RAM.csv'); V = params(sw)
    sd = Q.build(src, P); G, O = struct.unpack_from('<Hh', src, P['pvdk']); mlofs = SD.w(src, P['mlofs'])
    sw_rows, swr = sweep(sd, P, G, O, mlofs)
    r0, f0, s0, fl0 = run(src, P, V, Engine, sw)
    r1, f1, s1, fl1 = run(sd, P, V, map_sensor(G, O), sw)
    res = {}
    res['sweep: uhfm_w follows the stepped voltage'] = all(abs(x['uhfm'] - x['u']) <= 2 for x in sw_rows)
    res['sweep: state - expected max (hPa)'] = round(max(abs(x['state'] - x['expect']) for x in sw_rows), 1)
    res['sweep: steps capped at pvdkds + margin'] = sum(1 for x in sw_rows if x['capped'])
    res['sweep: raw HFM mass - (ml_w + MLOFS) max (0.1 kg/h)'] = max(abs(x['mraw'] - x['ml']) for x in sw_rows)
    res['sweep: range (hPa)'] = (min(x['state'] for x in sw_rows), max(x['state'] for x in sw_rows)); res['sweep resets'] = swr
    res['SD ps - true ps mean/max (hPa)'] = (round(sum(abs(r['ps'] - r['ps_true']) for r in r1) / len(r1), 1), round(max(abs(r['ps'] - r['ps_true']) for r in r1), 1))
    res['SD ps - true ps max after the first pull second (hPa)'] = round(max(abs(r['ps'] - r['ps_true']) for r in r1[12:]), 1)
    res['MAF ps - true ps mean (hPa)'] = round(sum(abs(r['ps'] - r['ps_true']) for r in r0) / len(r0), 1)
    res['peak rl SD / MAF'] = (max(r['rl'] for r in r1), max(r['rl'] for r in r0)); res['samples'] = (len(r0), len(r1)); res['top rpm SD / MAF'] = (r1[-1]['rpm'], r0[-1]['rpm'])
    res['faults MAF'] = f0; res['faults SD'] = f1; res['new faults'] = sorted(set(f1) - set(f0)); res['resets MAF / SD'] = (s0, s1)
    bits = [('%04X' % (0xFD00 + 2 * bo), int(stk, 16) >> 4) for q, stk, new, bo in P['dhfm'][:2]]
    res['fault bit / OK bit (SD, MAF)'] = [(a, bit, (fl1[a] >> bit) & 1, (fl0[a] >> bit) & 1) for a, bit in bits]
    json.dump(dict(profile=P, result=res, maf=r0, sd=r1, sweep=sw_rows), open(out, 'w'))
    print(b, os.path.basename(path)); [print('   %-58s %s' % (k, v)) for k, v in res.items()]
