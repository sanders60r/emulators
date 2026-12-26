import pickle, collections, json, sys
kids, blk, vals, txt, sc = pickle.load(open('vida/denso_vida.pkl', 'rb'))
res = {}
for v in (2848, 2435):
    ch = collections.defaultdict(list)
    for p, c, so in kids[v]: ch[p].append((int(so), c))
    d = {}
    for b in {c for p, c, so in kids[v] if blk[c][1] == '5'}:
        for so, c in sorted(ch[b]):
            if blk[c][1] != '8': continue
            r = (vals.get(c) or [[''] * 12])[0]
            s1 = sc.get(int(r[7])) if r[7].isdigit() else None; s2 = sc.get(int(r[11])) if r[11].isdigit() else None
            u = txt.get(int(r[6])) if r[6].isdigit() else None
            d.setdefault(blk[c][3], set()).add((blk[b][3], int(blk[c][6]), blk[c][2], s1, s2, u))
    res[v] = {k: sorted(x, key=str) for k, x in d.items()}
pickle.dump(res, open('vs_scale.pkl', 'wb'))
for s in sys.argv[1:]:
    for v in (2848, 2435): print(v, s, res[v].get(s))
