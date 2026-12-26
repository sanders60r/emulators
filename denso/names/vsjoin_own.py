# Like vsjoin.py for the VIDA variants given (e.g. 1503 1699, the 1E10 / BH10 own variants): vs_names_<v>.json
import json, pickle, collections, sys
kids, blk, vals, txt, sc = pickle.load(open('vida/denso_vida.pkl', 'rb'))
rows = json.load(open('vs_reid.json'))
bydid = collections.defaultdict(set)
for ecu, mode, did, name, tid in rows:
    if tid: bydid[did].add(tid)
for v in [int(x) for x in sys.argv[1:]]:
    ch = collections.defaultdict(list)
    for p, c, so in kids[v]: ch[p].append((int(so), c))
    tmap = collections.defaultdict(set)
    for b in {c for p, c, so in kids[v] if blk[c][1] == '5'}:
        prm = tuple(blk[c][3] for so, c in sorted(ch[b]) if blk[c][1] == '8')
        for so, c in ch[b]:
            if blk[c][1] == '8': tmap[blk[c][4]].add((blk[b][3], prm, int(blk[b][6])))
    hits = {}
    for did, tids in bydid.items():
        h = set()
        for t in tids: h |= tmap.get(t, set())
        if h: hits[did] = sorted(h)
    print(v, 'DIDs named', len(hits), 'single', sum(1 for h in hits.values() if len(h) == 1))
    for d in ('D998', 'DA47', 'D964', 'DAB3', 'D9A4', 'DA22', 'DAAE', 'DA66', '12D7'):
        print('  ', d, hits.get(d, [])[:3])
    json.dump(hits, open('vs_names_%d.json' % v, 'w'), indent=0)
