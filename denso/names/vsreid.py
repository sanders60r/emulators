import re, glob, collections, json
pat = re.compile(r'<identifier ([^>]*)>(.*?)</identifier>', re.S)
attr = re.compile(r'(\w+)="([^"]*)"')
rows = set()
for f in glob.glob('vscripts/*'):
    s = open(f, encoding='utf-8', errors='replace').read()
    for m in pat.finditer(s):
        a = dict(attr.findall(m.group(1)))
        if a.get('type') != 'REID': continue
        for p in re.finditer(r'<parameter ([^>]*)/?>', m.group(2)):
            pa = dict(attr.findall(p.group(1)))
            rows.add((a.get('ecu'), a.get('ecuMode'), a.get('value'), pa.get('name'), pa.get('textid')))
c = collections.Counter(r[0] for r in rows); print(c.most_common(30))
json.dump(sorted(rows), open('vs_reid.json', 'w'))
