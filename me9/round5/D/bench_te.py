"""Bench check of te_w's scaling (round 5, part D): the program's own long-word effective
injection time te_l (Ford A2L: ULONG, 1 us per bit) against the logged te_w (word, file
conversion x 0.016 ms) at the same moment, once per simulated second, engine running.
te_l's address in each program is carried by code match from PS50F100 (A2L 0x7FB9A0), as are
rk_w / frkate_w (for the record). te_w comes from the program's logging file.
    python bench_te.py OUT.json [PROGRAM ...]     (default PS50F100 P020G200 P010E500)
No CAN frames beyond enginerun.can_hook('feed') (which leaves 0x46 / 0x70 out), no overrides."""
import os, sys, json, collections, multiprocessing
sys.path.insert(0, r'D:\Foundation\emulators\me9'); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
PROFILE = [0, 0, 250, 1200, 800, 800, 800, (2000, 0.30), (2000, 0.30), (3000, 0.60), (3000, 0.60), 800, 800]
A2L = {'te_l': 0x7FB9A0, 'rk_w': 0x7FB130, 'frkate_w': 0x7FB134}


def addresses(prog):
    import carry
    out = {}
    for n, a in A2L.items():
        if prog == 'PS50F100': out[n] = (a, 1); continue
        carry.REFS[n] = [('PS50F100', a, 'A2L')]
        v = carry.carry(n, prog)
        if v:
            best = max(v.items(), key=lambda kv: len(kv[1])); out[n] = (best[0], len(best[1]))
    return out


def job(prog):
    import enginerun, engine, scaling, boot, carry
    ad = addresses(prog)
    te = [c for c in scaling.load_file(scaling.FOLDERS[prog][1][0])[1] if c['name'] == 'te_w'][0]
    st, rows = {}, []
    ob = boot.build
    def build(*a, **k):
        r = ob(*a, **k); st['b'] = r[2]; return r
    boot.build = build
    osr = engine.CrankModel.set_rpm
    def set_rpm(self, rpm):
        b = st.get('b')
        if b is not None:
            row = dict(rpm=self.rpm, te_w=b.rd16(te['address']))
            for n, (a, _) in ad.items():
                row[n] = (b.rd16(a) << 16 | b.rd16(a + 2)) if n == 'te_l' else b.rd16(a)
            rows.append(row)
        osr(self, rpm)
    engine.CrankModel.set_rpm = set_rpm
    enginerun.run(carry.P[prog], prog, PROFILE, [], can=enginerun.can_hook('feed', prog), lambda_=1.06)
    cmp_ = []
    for r in rows:
        if r['rpm'] < 600 or 'te_l' not in r or not r['te_l']: continue
        a, b = r['te_w'] * te['factor'], r['te_l'] * 0.001
        cmp_.append((r['rpm'], round(a, 4), round(b, 4)))
    ok = bool(cmp_) and all(abs(a - b) <= 0.02 + 0.01 * b for _, a, b in cmp_)
    return prog, dict(te_w_address='0x%X' % te['address'], factor=te['factor'],
                      carried={n: ['0x%X' % a, v] for n, (a, v) in ad.items()}, rows=rows, compare=cmp_, ok=ok)


if __name__ == '__main__':
    progs = sys.argv[2:] or ['PS50F100', 'P020G200', 'P010E500']
    with multiprocessing.Pool(min(3, len(progs))) as p: res = dict(p.map(job, progs))
    json.dump(res, open(sys.argv[1], 'w'), indent=1)
    for k, v in res.items():
        print(k, 'te_w', v['te_w_address'], 'carried', v['carried'], 'ok', v['ok'])
        print('   rpm / te_w ms / te_l ms:', v['compare'][:12])
