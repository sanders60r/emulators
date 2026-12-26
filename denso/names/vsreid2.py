import re, glob, collections, json
pat = re.compile(r'<identifier ([^>]*)>(.*?)</identifier>', re.S); attr = re.compile(r'(\w+)="([^"]*)"')
D = {w: set(json.load(open('dids_%s.json' % w))['dids']) for w in ('si6', 'v8')}
per = {}
for f in glob.glob('vscripts/*'):
    s = open(f, encoding='utf-8', errors='replace').read(); rr = []
    for m in pat.finditer(s):
        a = dict(attr.findall(m.group(1)))
        if a.get('type') != 'REID': continue
        for p in re.finditer(r'<parameter ([^>]*)/?>', m.group(2)):
            pa = dict(attr.findall(p.group(1))); rr.append((a.get('value'), pa.get('name'), pa.get('textid')))
    if rr: per[f] = rr
stats = []
for f, rr in per.items():
    ds = {r[0] for r in rr}
    stats.append((f, len(ds), len(ds & D['si6']), len(ds & D['v8'])))
good = [s for s in stats if s[1] >= 3 and max(s[2], s[3]) >= 0.9 * s[1]]
print('scripts with REIDs', len(stats), 'Denso-like', len(good))
json.dump({s[0]: per[s[0]] for s in good}, open('vs_denso_scripts.json', 'w'))
import itertools
print(sorted(good, key=lambda s: -s[1])[:10])
