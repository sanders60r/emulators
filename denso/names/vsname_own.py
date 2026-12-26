# Like vsname2.py for the VIDA variants given (si6 variant, v8 variant): vs_named_own.json
import json, pickle, collections, sys
kids, blk, vals, txt, sc = pickle.load(open('vida/denso_vida.pkl', 'rb'))
S = json.load(open('vs_denso_scripts.json'))
pairs = collections.defaultdict(set)
for f, rr in S.items():
    for did, name, tid in rr: pairs[did].add((tid, name))
out = {}
for w, v in (("si6", int(sys.argv[1])), ("v8", int(sys.argv[2]))):
    dids = json.load(open('dids_%s.json' % w))['dids']
    ch = collections.defaultdict(list)
    for p, c, so in kids[v]: ch[p].append((int(so), c))
    tmap = collections.defaultdict(set)
    for b in {c for p, c, so in kids[v] if blk[c][1] == '5'}:
        prm = tuple(blk[c][3] for so, c in sorted(ch[b]) if blk[c][1] == '8')
        for so, c in ch[b]:
            if blk[c][1] == '8': tmap[blk[c][4]].add((blk[b][3], prm, int(blk[b][6])))
    named = {}
    for d, ps in pairs.items():
        if d not in dids: continue
        L = len(dids[d]) // 2
        c = set()
        for tid, nm in ps: c |= {h for h in tmap.get(tid, ()) if h[2] == 8 * L}
        syms = {h[1] for h in c}
        named[d] = {'L': L, 'script_names': sorted({nm for t, nm in ps}), 'cands': sorted(c)}
    out[w] = named
    print(w, len(named), 'unique', sum(1 for x in named.values() if len({h[1] for h in x['cands']}) == 1))
json.dump(out, open('vs_named_own.json', 'w'), indent=0)
for d, x in sorted(out['si6'].items())[:60]: print(d, x['L'], x['script_names'][:2], [h[:2] for h in x['cands']][:2])
