"""Carry identifier RAM addresses (P1 identifier tables) to another ME9 image by code match (xport.py's method)."""
import sys, os, collections, csv
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import xport, enginerun, vcar
PIDS = [int(x, 16) for x in sys.argv[2].split(',')]
target = sys.argv[1]; out = sys.argv[3]
tf = open(target, 'rb').read(); tr2, tr13 = xport.bases(target); tidx = xport.index(tf)
votes = collections.defaultdict(lambda: collections.defaultdict(set)); meta = {}
for prog, path in enginerun.programs():
    ids = vcar.identifier_ram(prog)
    f = open(path, 'rb').read(); r2, r13 = xport.bases(path)
    by = collections.defaultdict(list)
    for pid in PIDS:
        if pid in ids: by[ids[pid][0]].append(pid); meta.setdefault(pid, ids[pid])
    st = xport.sites(f, r2, r13, set(by))
    for a, pcs in st.items():
        for pc in pcs:
            w = xport.window(f, pc)
            if w is None: continue
            h = xport.find(tidx, w)
            if len(h) != 1: continue
            ta = xport.ea_at(tf, h[0], tr2, tr13)
            if ta is None: continue
            for pid in by[a]: votes[pid][ta].add((prog, pc))
    print(prog, 'done', flush=True)
rows = []
for pid in PIDS:
    v = votes.get(pid, {}); ranked = sorted(v.items(), key=lambda x: -len(x[1]))
    best = ranked[0] if ranked else None; m = meta.get(pid)
    rows.append(dict(PID='0x%04X' % pid, address='0x%X' % best[0] if best else '', bytes=m[1] if m else '', kind=m[2] if m else '',
                     votes=len(best[1]) if best else 0, total=sum(len(s) for s in v.values()),
                     programs=len({p for p, _ in best[1]}) if best else 0, others=' '.join('0x%X:%d' % (a, len(s)) for a, s in ranked[1:4])))
for r in rows: print(r)
with open(out, 'w', newline='') as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
