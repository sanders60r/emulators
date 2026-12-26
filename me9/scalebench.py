"""Bench side of the scaling proof (scaling.py): physical inputs the bench sets, against the
channels' converted readings.

Each second (just before the next profile step) the bench's inputs are taken: engine speed
(CrankModel), the QADC voltages it applies (battery 0x17, HFM 0x16, LSU pump voltage 0x1C, rear
O2), and each logging-file channel's raw value converted with the file's factor / offset.
Comparisons (steady seconds only, engine running for the speed):
  nmot_w   = engine speed, within 0.5 %
  uhfm_w   = HFM voltage, within 0.02 V          ushk = rear O2 voltage, within 0.02 V
  uulsuv_w = LSU sensor voltage, within 0.02 V   ub   = battery voltage x 4.8 (the divider the
             program's ub = raw * 0x3C5 / 16 implies), within 0.2 V
    python me9/scalebench.py OUT.json [PROGRAM ...]
"""
import os, sys, json, multiprocessing
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enginerun, engine, scaling

FOCUS = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\_Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin'
PROFILE = [0, 0, 250, 1200, 800, 800, 800, (2000, 0.30), (2000, 0.30), (3000, 0.60), (3000, 0.60), 800, 800]
TESTS = {'nmot_w': ('rpm', 0.005, 'rel'), 'uhfm_w': (0x16, 0.02, 'abs'), 'ushk': ('ushk', 0.02, 'abs'),
         'uulsuv_w': (0x1C, 0.02, 'abs'), 'ub': (0x17, 0.2, 'ub')}


def job(prog):
    path = FOCUS if prog == 'PS50F100' else dict(enginerun.programs()).get(prog)
    if prog == 'P020G200': path = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S27438 - 3X25T00\0261209108_xRom v70.bin'
    folder = scaling.FOLDERS[prog][1][0]
    chs = {c['name']: c for c in scaling.load_file(folder)[1] if c['name'] in TESTS}
    import vcar
    ids = vcar.identifier_ram(prog)
    for c in chs.values():                 # identifier channels (0x1D00xxxx): the RAM the identifier reads
        if c['address'] >> 16 == 0x1D00 and (c['address'] & 0xFFFF) in ids:
            c['address'], n, _ = ids[c['address'] & 0xFFFF]; c['word'] = n == 2
    st = {}; rows = []
    oq, oc = engine.Qadc.__init__, engine.CrankModel.__init__
    def qi(self, *a, **k): oq(self, *a, **k); st['q'] = self
    def ci(self, *a, **k): oc(self, *a, **k); st['e'] = self
    engine.Qadc.__init__, engine.CrankModel.__init__ = qi, ci
    import boot
    ob = boot.build
    def build(*a, **k):
        r = ob(*a, **k); st['b'] = r[2]; return r
    boot.build = build
    import lambdasens
    ol = lambdasens.LambdaSensors.__init__
    def li(self, *a, **k): ol(self, *a, **k); st['l'] = self
    lambdasens.LambdaSensors.__init__ = li
    osr = engine.CrankModel.set_rpm
    def set_rpm(self, rpm):
        b, q = st.get('b'), st.get('q')
        if b is not None and q is not None:
            row = dict(rpm=self.rpm, volts={k: q.volts.get(k) for k in (0x16, 0x17, 0x1C)},
                       ushk=q.volts.get(st['l'].ushk_ch) if 'l' in st else None, ch={})
            for n, c in chs.items():
                raw = (b.rd16 if c['word'] else b.rd8)(c['address'])
                if c['signed']: raw = raw - (0x10000 if c['word'] else 0x100) if raw & (0x8000 if c['word'] else 0x80) else raw
                row['ch'][n] = raw * c['factor'] + c['offset']
            rows.append(row)
        osr(self, rpm)
    engine.CrankModel.set_rpm = set_rpm
    can = enginerun.can_hook('feed', prog)
    enginerun.run(path, prog, PROFILE, [], can=can, lambda_=1.06)
    out = {}
    for n in chs:
        test = TESTS[n]; ok_all = []; text = []
        for r in rows[3:]:
            if r['rpm'] < 600: continue
            v = r['ch'][n]
            if test[0] == 'rpm': want = r['rpm']
            elif test[0] == 'ushk': want = r['ushk']
            elif test[2] == 'ub': want = r['volts'][0x17] * 4.8
            else: want = r['volts'][test[0]]
            if want is None: continue
            ok = abs(v - want) <= (test[1] * want if test[2] == 'rel' else test[1])
            ok_all.append(ok); text.append('%.3g/%.3g' % (v, want))
        if ok_all:
            out[n] = [dict(ok=all(ok_all), text='%s read / bench set: %s' % (n, ', '.join(text[:6])))]
    return prog, out


if __name__ == '__main__':
    progs = sys.argv[2:] or list(scaling.FOLDERS)
    with multiprocessing.Pool(min(5, len(progs))) as p: res = dict(p.map(job, progs))
    json.dump(res, open(sys.argv[1], 'w'), indent=1)
    for k, v in res.items():
        for n, b in v.items(): print(k, n, b[0]['ok'], b[0]['text'][:120])
