"""Settle the open ME9 definition conflicts (ME9_definitions_conflicts_2026-12-15.csv) on data
(17 Dec 2026). For each conflict the object's value (or axis) is read in the program's image at
the current address and at the code-matched one, with the XDF's size and conversion, and compared
with the same object in the references: the Focus RS image (Focus RS XDF, checked against its own
A2L, xdfcheck.py) and the other Volvo programs whose XDF has the object at an address not in
conflict. A candidate matches a reference when all its points agree within 2 % (an axis or map:
80 % of the points). Resolved when the two candidates read differently and only one matches at
least one reference: 'current' (keep) or 'code-matched' (move). A 0 / 1 / -1 scalar or a flat
array needs two references. Otherwise still open.
    python me9/conflicts.py --md OUT.md --csv OUT.csv
"""
import os, sys, csv, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck as X, enginerun

LIB = r'D:\Foundation\ME9_Logging_Library'
SRC = os.path.join(LIB, 'ME9_definitions_conflicts_2026-12-15.csv')


def match(va, vb):
    if not va or not vb or len(va) != len(vb): return False
    ok = sum(abs(x - y) <= 0.02 * max(abs(x), abs(y)) + 1e-6 for x, y in zip(va, vb))
    return ok == len(va) if len(va) == 1 else ok >= 0.8 * len(va)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--md'); ap.add_argument('--csv')
    a = ap.parse_args()
    rows = list(csv.DictReader(open(SRC, encoding='utf-8-sig')))
    progs = dict(enginerun.programs())
    imgs, objs = {}, {}
    for xdf, b in X.BINS.items():
        imgs[xdf] = open(progs.get(b, b), 'rb').read()
        objs[xdf] = {n: info for n, t, k, info in X.xdf_objects(os.path.join(X.XDFDIR, xdf))}
    fimg = open(X.FOCUS_BIN, 'rb').read()
    ford = {n: info for n, t, k, info in X.xdf_objects(X.FOCUS_XDF)}
    conflicted = {(r['definition'] + '.xdf', r['object']) for r in rows}
    out = []
    fv = lambda v: '/'.join('%.4g' % x for x in v[:4]) + ('...' if len(v) > 4 else '')
    for r in rows:
        xdf = r['definition'] + '.xdf'
        cur = dict(t.split('=') for t in r['current'].split()); cm = dict(t.split('=') for t in r['code-matched'].split())
        res = dict(r, verdict='open', evidence='')
        votes, ev = [], []
        for part in cur:
            if part not in cm: continue
            o = objs[xdf].get(r['object'], {}).get(part)
            if not o: ev.append('%s: not in the XDF' % part); continue
            img = imgs[xdf]
            vc = X.values(img, dict(o, addr=int(cur[part], 16))); vm = X.values(img, dict(o, addr=int(cm[part], 16)))
            if vc is None or vm is None: ev.append('%s: not readable' % part); continue
            if match(vc, vm): ev.append('%s: both places read the same' % part); continue
            refs = []
            f = ford.get(r['object'], {}).get(part)
            if f and f['n'] == o['n']: refs.append(('Focus RS', X.values(fimg, f)))
            for x2, ob2 in objs.items():
                if x2 == xdf or (x2, r['object']) in conflicted: continue
                p2 = ob2.get(r['object'], {}).get(part)
                if p2 and p2['n'] == o['n']: refs.append((x2.replace('.xdf', '').replace('ME9_', ''), X.values(imgs[x2], p2)))
            hc = [n for n, v in refs if match(vc, v)]; hm = [n for n, v in refs if match(vm, v)]
            ev.append('%s: current %s matches %s; code-matched %s matches %s' % (part, fv(vc), ', '.join(hc) or 'none', fv(vm), ', '.join(hm) or 'none'))
            def strong(v, hits):     # a 0 / 1 flag or a flat array matching by chance is not enough
                trivial = len(set(round(x, 6) for x in v)) == 1 and (len(v) > 1 or round(v[0], 6) in (0, 1, -1))
                return len(hits) >= 2 or (hits and not trivial)
            if hc and not hm:
                votes.append('keep current' if strong(vc, hc) else 'weak')
            elif hm and not hc:
                votes.append('move to code-matched' if strong(vm, hm) else 'weak')
        res['evidence'] = '; '.join(ev)
        if votes and len(set(votes)) == 1 and votes[0] != 'weak': res['verdict'] = votes[0]
        out.append(res)
    c = collections.Counter(r['verdict'] for r in out); print(c)
    if a.csv:
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), lineterminator='\n'); w.writeheader(); w.writerows(out)
    if a.md:
        L = ['# ME9 definition conflicts settled on data (17 Dec 2026)', '', 'Made by `me9/conflicts.py` (method in its docstring) from the 466 open conflicts of',
             '`ME9_definitions_conflicts_2026-12-15.csv`.', '', '| result | conflicts |', '|---|---|'] + ['| %s | %d |' % kv for kv in c.most_common()] + \
            ['', '| definition | object | current | code-matched | result | evidence |', '|---|---|---|---|---|---|']
        for r in out:
            if r['verdict'] != 'open':
                L.append('| %s | %s | %s | %s | %s | %s |' % (r['definition'], r['object'], r['current'], r['code-matched'], r['verdict'], r['evidence'][:200]))
        open(a.md, 'w', encoding='utf-8', newline='\n').write('\n'.join(L) + '\n')
    return out


if __name__ == '__main__':
    main()
