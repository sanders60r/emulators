"""Round 5 (17 Dec 2026): merge the agents' code evidence and apply only proven fixes to the ME9 XDFs.
  A.csv (code use) + B.csv (ECU lookups run on the bench): 'fix' rows -> sign flag and, where the factor
    is shown, the equation. A and B agree on all 75 parts both cover. B's 'structure' rows (KLPRDKVS*:
    the 'z' is really a y axis, 4x4 map) are not applied here: reported only.
  C.csv (address the matched code reads): 'move' / 'other_address' rows backed by the Focus RS code
    (A2L-checked) only; donor-only and by-refutation rows are not applied. Parts the XDF lacks are not added.
An object is changed only when its name is unique in the XDF. Dated note with the old value at the front
of the description.   python me9/round5/apply.py LOG.csv
"""
import os, re, sys, csv, collections
HERE = os.path.dirname(os.path.abspath(__file__)); ME9 = os.path.dirname(HERE)
sys.path.insert(0, ME9)
import xdfcheck as X, xdffix as F

R5 = os.path.join(ME9, 'out', 'round5')


def parse_a(p):
    sg = p.split()[0][0] == 'S'; m = re.match(r'\S+ (\S+)', p)
    return sg, (None if '(factor not shown' in p or not m else m.group(1))


def parse_b(p):
    m = re.search(r', (X[^\s\[]*)', p); return p.startswith('s'), (m.group(1) if m else None)


def main():
    conv = {}
    for src, fn, pr in (('A', 'A.csv', parse_a), ('B', 'B.csv', parse_b)):
        for r in csv.DictReader(open(os.path.join(R5, fn), encoding='utf-8')):
            if r['verdict'] != 'fix' or 'structure' in r['proven_eq']: continue
            k = (r['xdf'], r['name'], r['part']); sg, eq = pr(r['proven_eq'])
            old = conv.get(k)
            conv[k] = dict(signed=sg, eq=eq or (old or {}).get('eq'), src=((old or {}).get('src', '') + src))
    moves = [r for r in csv.DictReader(open(os.path.join(R5, 'C.csv'), encoding='utf-8'))
             if r['verdict'] in ('move', 'other_address') and 'Focus RS (A2L-backed)' in r['evidence']]
    todo = collections.defaultdict(list)
    for (xdf, n, p), v in conv.items(): todo[xdf].append(('conv', n, p, v))
    for r in moves: todo[r['definition'] + '.xdf'].append(('move', r['object'], None, r))
    log = []
    for xdf, items in sorted(todo.items()):
        path = os.path.join(X.XDFDIR, xdf)
        x = open(path, encoding='latin-1', newline='').read()
        names = collections.defaultdict(list)
        for n, k, s, e in F.blocks(x): names[n].append((k, s, e))
        edits = {}
        def get(k, s, e): return edits.get(s, (e, x[s:e]))[1]
        for what, n, part, v in items:
            cand = names.get(n, [])
            if len(cand) != 1:
                log.append(dict(xdf=xdf, name=n, kind=what, change='', applied='skipped: %d objects' % len(cand))); continue
            k, s, e = cand[0]; b = get(k, s, e)
            if what == 'move':
                cur = dict(t.split('=') for t in v['current'].split()); new = dict(t.split('=') for t in v['new'].split())
                ch = []
                for pt, a in cur.items():
                    if pt not in new or new[pt].lower() == a.lower(): continue
                    sp = F.part_span(b, k, pt)
                    if not sp: continue
                    seg = b[sp[0]:sp[1]]; pat = re.compile(r'(mmedaddress=")%s(")' % re.escape(a), re.I)
                    if pat.search(seg):
                        seg = pat.sub(lambda m: m.group(1) + new[pt] + m.group(2), seg, count=1)
                        b = b[:sp[0]] + seg + b[sp[1]:]; ch.append('%s %s->%s' % (pt, a, new[pt]))
                if ch:
                    b = F.note(b, 'Moved (%s): the Focus RS code (addresses checked against its A2L), matched into this program, reads the new place (round5 C).' % ', '.join(ch))
                    edits[s] = (e, b)
                log.append(dict(xdf=xdf, name=n, kind='address', change=v['current'] + ' -> ' + v['new'], applied=len(ch) or 'not found as written'))
                continue
            sp = F.part_span(b, k, part)
            if not sp: log.append(dict(xdf=xdf, name=n, kind='conv ' + part, change='', applied='part not found')); continue
            seg = b[sp[0]:sp[1]]; ch = []
            em = re.search(r'<EMBEDDEDDATA([^>]*)/>', seg)
            if not em: log.append(dict(xdf=xdf, name=n, kind='conv ' + part, change='', applied='no data element')); continue
            attrs = em.group(1); tf = re.search(r'mmedtypeflags="(0x[0-9A-Fa-f]+)"', attrs)
            f0 = int(tf.group(1), 16) if tf else 0
            f1 = (f0 | 1) if v['signed'] else (f0 & ~1)
            if f1 != f0:
                na = re.sub(r'mmedtypeflags="0x[0-9A-Fa-f]+"', 'mmedtypeflags="0x%X"' % f1, attrs) if tf else ' mmedtypeflags="0x%X"' % f1 + attrs
                seg = seg[:em.start(1)] + na + seg[em.end(1):]; ch.append('%s (was %s)' % ('signed' if v['signed'] else 'unsigned', 'signed' if f0 & 1 else 'unsigned'))
            if v['eq']:
                mm = re.search(r'<MATH equation="([^"]*)"', seg)
                lo, ln = (X.lin_of(mm.group(1)) if mm else (1.0, 0.0)), X.lin_of(v['eq'])
                if ln and not (lo and abs(lo[0] - ln[0]) <= 1e-6 * abs(ln[0]) and abs(lo[1] - ln[1]) < 1e-6):
                    if mm:
                        seg = seg[:mm.start(1)] + v['eq'] + seg[mm.end(1):]; ch.append('%s (was %s)' % (v['eq'], mm.group(1)))
                    else:
                        log.append(dict(xdf=xdf, name=n, kind='conv ' + part, change=v['eq'], applied='no equation element')); 
            if ch:
                b = b[:sp[0]] + seg + b[sp[1]:]
                b = F.note(b, '%s: %s, shown by the ECU code (round5 %s).' % ('value' if part == 'z' else part + ' axis', ', '.join(ch),
                           'code use + bench lookup' if v['src'] in ('AB', 'BA') else 'bench lookup' if v['src'] == 'B' else 'code use'))
                edits[s] = (e, b)
            log.append(dict(xdf=xdf, name=n, kind='conv ' + part + ' ' + v['src'], change='; '.join(ch) or 'already so', applied=1 if ch else 0))
        out, pos = [], 0
        for s in sorted(edits):
            e, b = edits[s]; out.append(x[pos:s]); out.append(b); pos = e
        out.append(x[pos:]); y = ''.join(out)
        print(xdf, 'objects changed', len(edits))
        if y != x: open(path, 'w', encoding='latin-1', newline='').write(y)
    with open(sys.argv[1], 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=['xdf', 'name', 'kind', 'change', 'applied'], lineterminator='\n'); w.writeheader(); w.writerows(log)
    print(collections.Counter((l['kind'].split()[0], str(l['applied'])[:9]) for l in log))


if __name__ == '__main__':
    main()
