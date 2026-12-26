"""uniq_<w>.json = the names from the later VIDA variant (Denso identifiers: 2848 SI6T, 2435 CV8),
plus the DIDs only the ECU's own variant (1503 for 1E10, 1699 for BH10) names uniquely.
The own variant is the cross-check: where both name a DID, the later variant's identifier is kept.
    python uniq_merge.py w later.json own.json"""
import json, sys
w, a, b = sys.argv[1:4]
A = json.load(open(a)); B = json.load(open(b)); out = {}
for d, x in A.items(): x['src'] = 'later variant' + (' + own variant' if d in B else ''); out[d] = x
for d, x in B.items():
    if d not in out: x['src'] = 'own variant'; out[d] = x
json.dump(out, open('uniq_%s.json' % w, 'w'), indent=0)
print(w, 'later', len(A), 'own', len(B), 'both', len(set(A) & set(B)), 'merged', len(out))
