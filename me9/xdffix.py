"""Apply the proven ME9 fixes of 17 Dec 2026 to the XDFs (Sanders_Auto_XDF_Picker/XDF_definitions).
  - conversions: out/xdf_conversions_2026-12-17.csv rows 'wrong (data)' / 'wrong (shared axis)'
    (new MATH equation) and the Focus RS sign rows 'wrong' (mmedtypeflags bit 0 per its A2L);
  - addresses: out/conflicts_settled_2026-12-17.csv rows 'move to code-matched'.
An object is found by its name (title before ' - '); a conversion fix is applied only when the name
is unique in that XDF (or, for a shared axis, its axis address matches). A dated note goes at the
front of the description. Writes a log csv. python me9/xdffix.py LOG.csv [--dry]
"""
import os, re, sys, csv, ast
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck as X

HERE = os.path.dirname(os.path.abspath(__file__))
NOTE = '[17 Dec 2026] '


def eqstr(a, b):
    f = lambda v: ('%.12f' % v).rstrip('0').rstrip('.')
    s = 'X*' + f(a)
    if abs(b) > 1e-12: s += ('+' if b > 0 else '-') + f(abs(b))
    return s


def blocks(x):
    for kind in ('XDFTABLE', 'XDFCONSTANT'):
        for m in re.finditer(r'<%s\b.*?</%s>' % (kind, kind), x, re.S):
            t = re.search(r'<title>(.*?)</title>', m.group(0), re.S).group(1).strip()
            yield t.split(' - ')[0].strip(), kind, m.start(), m.end()


def part_span(b, kind, part):
    """(start, end) of the part's text inside block b."""
    if kind == 'XDFCONSTANT': return 0, len(b)
    m = re.search(r'<XDFAXIS id="%s".*?</XDFAXIS>' % part, b, re.S)
    return (m.start(), m.end()) if m else None


def note(b, text):
    if '<description>' in b: return b.replace('<description>', '<description>' + NOTE + text + ' ', 1)
    if '<description />' in b: return b.replace('<description />', '<description>' + NOTE + text + '</description>', 1)
    i = b.rindex('</'); return b[:i] + '<description>' + NOTE + text + '</description>' + b[i:]


def main():
    log_path = sys.argv[1]; dry = '--dry' in sys.argv
    cp = [a[7:] for a in sys.argv if a.startswith('--conv=')]
    conv = list(csv.DictReader(open(cp[0] if cp else os.path.join(HERE, 'out', 'xdf_conversions_2026-12-17.csv'), encoding='utf-8')))
    mv = [] if cp else list(csv.DictReader(open(os.path.join(HERE, 'out', 'conflicts_settled_2026-12-17.csv'), encoding='utf-8')))
    todo = {}
    for r in conv:
        if r['verdict'] == 'wrong (data)' or (r['verdict'] == 'wrong (shared axis)' and not r['name'].startswith('unk_')) or (r['verdict'] == 'wrong' and 'FOCUS_RS' in r['xdf']):
            todo.setdefault(r['xdf'], []).append(('conv', r))
    for r in mv:
        if r['verdict'] == 'move to code-matched': todo.setdefault(r['definition'] + '.xdf', []).append(('move', r))
    log = []
    for xdf, items in sorted(todo.items()):
        path = os.path.join(X.XDFDIR, xdf)
        x = open(path, encoding='latin-1', newline='').read()
        names = {}
        for n, k, s, e in blocks(x): names.setdefault(n, []).append((k, s, e))
        edits = {}                                   # block start -> (end, new text)
        def get(k, s, e): return edits.get(s, (e, x[s:e]))[1]
        for what, r in items:
            n = r['name'] if what == 'conv' else r['object']
            cand = names.get(n, [])
            if what == 'move':
                cur = dict(t.split('=') for t in r['current'].split()); new = dict(t.split('=') for t in r['code-matched'].split())
                hit = 0
                for k, s, e in cand:
                    b = get(k, s, e); ch = []
                    for part, a in cur.items():
                        if part not in new or a == new[part]: continue
                        sp = part_span(b, k, part)
                        if not sp: continue
                        seg = b[sp[0]:sp[1]]
                        pat = re.compile(r'(mmedaddress=")%s(")' % re.escape(a), re.I)
                        if pat.search(seg):
                            seg = pat.sub(lambda m: m.group(1) + new[part] + m.group(2), seg, 1)
                            b = b[:sp[0]] + seg + b[sp[1]:]; ch.append('%s %s->%s' % (part, a, new[part]))
                    if ch:
                        b = note(b, 'Moved to the place the code matching found (%s): its values equal the same object in other programs / the Focus RS (conflicts_settled_2026-12-17).' % ', '.join(ch))
                        edits[s] = (e, b); hit += 1
                log.append(dict(xdf=xdf, name=n, kind='address', change=r['current'] + ' -> ' + r['code-matched'], applied=hit))
                continue
            fixes = ast.literal_eval(r['fix'] or '[]')
            if r['verdict'] == 'wrong':                    # Focus RS sign from its A2L
                if len(cand) != 1: log.append(dict(xdf=xdf, name=n, kind='sign', change=r['wrong'], applied='skipped: %d objects' % len(cand))); continue
                k, s, e = cand[0]; b = get(k, s, e)
                want = 'unsigned' if 'signed, A2L U' in r['wrong'] else 'signed'
                def flip(m):
                    v = int(m.group(2), 16); v = (v & ~1) if want == 'unsigned' else (v | 1)
                    return m.group(1) + '0x%X' % v + m.group(3)
                sp = part_span(b, k, 'z'); seg = b[sp[0]:sp[1]]
                seg = re.sub(r'(mmedtypeflags=")(0x[0-9A-Fa-f]+)(")', flip, seg, count=1)
                b = note(b[:sp[0]] + seg + b[sp[1]:], 'Value %s, as the Ford ME9 A2L (P050F100) has it.' % want)
                edits[s] = (e, b); log.append(dict(xdf=xdf, name=n, kind='sign', change='value -> ' + want, applied=1)); continue
            for part, f in fixes:
                eq = f if isinstance(f, str) else eqstr(*f)
                if r['verdict'] == 'wrong (shared axis)':
                    addr = re.search(r'axis at (0x[0-9A-F]+)', r['notes']).group(1)
                    pick = [c for c in cand if re.search(r'<XDFAXIS id="%s".*?mmedaddress="%s"' % (part, addr), get(*c), re.S | re.I)]
                else:
                    pick = cand if len(cand) == 1 else []
                if not pick:
                    log.append(dict(xdf=xdf, name=n, kind='conversion ' + part, change=eq, applied='skipped: %d objects' % len(cand))); continue
                for k, s, e in pick:
                    b = get(k, s, e); sp = part_span(b, k, part)
                    seg = b[sp[0]:sp[1]]
                    old = re.search(r'<MATH equation="([^"]*)"', seg)
                    if not old: continue
                    lo, ln = X.lin_of(old.group(1)), X.lin_of(eq)
                    if lo and ln and abs(lo[0] - ln[0]) <= 1e-9 * abs(ln[0]) and abs(lo[1] - ln[1]) < 1e-9: continue
                    seg = seg[:old.start(1)] + eq + seg[old.end(1):]
                    why = ('shared axis: same equation as the other objects on it, proven on the Focus RS breakpoints' if r['verdict'] == 'wrong (shared axis)'
                           else 'A2L conversion, proven: the values then equal the Focus RS')
                    b = note(b[:sp[0]] + seg + b[sp[1]:], '%s conversion %s (was %s): %s.' % ('value' if part == 'z' else part + ' axis', eq, old.group(1), why))
                    edits[s] = (e, b)
                    log.append(dict(xdf=xdf, name=n, kind='conversion ' + part, change='%s -> %s' % (old.group(1), eq), applied=1))
        out, pos = [], 0
        for s in sorted(edits):
            e, b = edits[s]; out.append(x[pos:s]); out.append(b); pos = e
        out.append(x[pos:]); y = ''.join(out)
        print(xdf, 'objects changed', len(edits))
        if not dry and y != x: open(path, 'w', encoding='latin-1', newline='').write(y)
    with open(log_path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=['xdf', 'name', 'kind', 'change', 'applied'], lineterminator='\n'); w.writeheader(); w.writerows(log)
    import collections
    print(collections.Counter((l['kind'].split()[0], str(l['applied'])[:7]) for l in log))


if __name__ == '__main__':
    main()
