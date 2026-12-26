"""Merge round5/B/parts/*.csv into out/round5/B.csv (xdf,name,part,current_eq,proven_eq,verdict,evidence)
and list the unproven constants (A2L VALUE) as no_evidence: they are not read through a map / curve
lookup routine, so this method does not reach them."""
import csv, glob, os, collections, re
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = r'D:\Foundation\emulators\me9\out\round5\B.csv'
CONV = r'D:\Foundation\emulators\me9\out\xdf_conversions_2026-12-17.csv'
FIX = r'D:\Foundation\emulators\me9\out\xdf_fixes_applied_2026-12-17.csv'
COLS = ['xdf', 'name', 'part', 'current_eq', 'proven_eq', 'verdict', 'evidence']

rows = []
for f in sorted(glob.glob(os.path.join(HERE, 'parts', '*.csv'))):
    ctl = f.endswith('_control.csv')
    for r in csv.DictReader(open(f, encoding='utf-8')):
        ev = r['evidence']
        if ctl: ev = 'CONTROL (%s) | %s' % (r['disputed'], ev)
        elif r['disputed']: ev = '%s | disputed: %s' % (ev, r['disputed'])
        rows.append(dict(xdf=r['xdf'], name=r['name'], part=r['part'], current_eq=r['current_eq'],
                         proven_eq=r['proven_eq'], verdict=r['verdict'], evidence=ev))
done = {(r['xdf'], r['name']) for r in rows if not r['evidence'].startswith('CONTROL')}
for r in csv.DictReader(open(CONV, encoding='utf-8')):
    if r['verdict'] != 'unproven' or (r['xdf'], r['name']) in done: continue
    done.add((r['xdf'], r['name']))
    rows.append(dict(xdf=r['xdf'], name=r['name'], part='z', current_eq='', proven_eq='', verdict='no_evidence',
                     evidence='%s: not read through a map / curve lookup routine; not reached by this method | disputed: %s' % (r['type'], r['wrong'])))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=COLS, lineterminator='\n'); w.writeheader(); w.writerows(rows)
ctl = [r for r in rows if r['evidence'].startswith('CONTROL')]
unp = [r for r in rows if not r['evidence'].startswith('CONTROL')]
print('rows', len(rows))
print('unproven set', collections.Counter(r['verdict'] for r in unp))
print('  maps/curves', collections.Counter(r['verdict'] for r in unp if 'not reached by this method' not in r['evidence']))
print('control set', collections.Counter(r['verdict'] for r in ctl))
