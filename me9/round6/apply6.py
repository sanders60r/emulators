"""Round 6 (17 Dec 2026): apply the proven XDF fixes from out/round6 E/E2, F, G to the ME9 XDFs.
 E/E2: replacement / new objects (E_objects/<xdf>__<uid>.xml; rows marked SUPERSEDED are skipped).
 G: set_address (KLPRDKVS* rows skipped: E2 replaces those objects), flag_suspect -> description note.
 F: set_address (not when the new place is already used by another object: note only), set_conversion,
    rename (only when the Focus RS code names the place; else note only), remove (identical copies and
    proven non-objects), flag_suspect -> description note.
Objects are found by uniqueid. Log csv.     python me9/round6/apply6.py LOG.csv
"""
import os, re, sys, csv, glob, collections
HERE = os.path.dirname(os.path.abspath(__file__)); ME9 = os.path.dirname(HERE)
sys.path.insert(0, ME9)
import xdfcheck as X, xdffix as F
R6 = os.path.join(ME9, 'out', 'round6')


def blocks(x):
    for kind in ('XDFTABLE', 'XDFCONSTANT', 'XDFFLAG'):
        for m in re.finditer(r'<%s\b[^>]*uniqueid="(0x[0-9A-Fa-f]+)".*?</%s>' % (kind, kind), x, re.S):
            yield m.group(1).upper(), kind, m.start(), m.end()


def esc(t):
    import html
    return html.escape(html.unescape(t), quote=True)


def note(b, t): return F.note(b, esc(t))


def spec(s): return dict(t.split('=') for t in s.replace(',', ' ').split() if '=' in t)


def focus_named(e):
    m = re.search(r'code forming this address is (\S+) in ([^;]*)', e)
    return bool(m and 'FOCUS' in m.group(2)) or 'focus.a2l' in e.lower()


def main():
    ops = collections.defaultdict(list)          # (xdf, uid) -> [(op, data)]
    new = collections.defaultdict(list)
    sup = {(r['xdf'], r['uniqueid'].upper()) for r in csv.DictReader(open(os.path.join(R6, 'E.csv'), encoding='utf-8'))
           if 'SUPERSEDED' in (r.get('evidence') or '') or 'SUPERSEDED' in r.get('action', '')}
    e2 = {(r['xdf'], r['uniqueid'].upper()): r['action'] for r in csv.DictReader(open(os.path.join(R6, 'E2.csv'), encoding='utf-8'))}
    for fn in glob.glob(os.path.join(R6, 'E_objects', '*.xml')):
        xdf, uid = os.path.basename(fn)[:-4].split('__'); uid = uid.upper()
        ops[(xdf, uid)].append(('replace', open(fn, encoding='latin-1').read().strip()))
    for r in csv.DictReader(open(os.path.join(R6, 'G.csv'), encoding='utf-8')):
        k = (r['xdf'], r['uniqueid'].upper())
        if r['title'].startswith('KLPRDKVS'): continue
        if r['action'] == 'set_address': ops[k].append(('move', (spec(r['old']), spec(r['new']), 'Focus RS code (A2L-checked) matched into this program forms the new place (round6 G)')))
        elif r['action'] == 'flag_suspect': ops[k].append(('note', 'Suspect / do not use: ' + r['evidence'].replace('Suspect / do not use: ', '')[:500]))
    for r in csv.DictReader(open(os.path.join(R6, 'F.csv'), encoding='utf-8')):
        k = (r['xdf'], r['uniqueid'].upper()); a = r['action']; ev = r['evidence']
        if a == 'set_address':
            o, n = {r['part']: r['old']}, {r['part']: r['new']}
            if 'now also used by' in ev: ops[k].append(('note', 'Possibly at %s=%s (%s) - not moved: that place is used by another object here.' % (r['part'], r['new'], ev[:300])))
            else: ops[k].append(('move', (o, n, ev[:250] + ' (round6 F)')))
        elif a == 'set_conversion': ops[k].append(('conv', (r['part'], dict(t.split('=') for t in r['new'].split(';')), ev[:200])))
        elif a == 'rename':
            if focus_named(ev): ops[k].append(('rename', (r['new'], ev[:250])))
            else: ops[k].append(('note', 'Probably %s (%s) - not renamed: named from Volvo programs only.' % (r['new'].split(' - ')[0], ev[:250])))
        elif a == 'remove': ops[k].append(('remove', ev[:200]))
        elif a == 'flag_suspect': ops[k].append(('note', ev if ev.startswith('Suspect') else 'Suspect / do not use: ' + ev[:500]))
    byx = collections.defaultdict(dict)
    for (xdf, uid), l in ops.items(): byx[xdf][uid] = l
    log = []
    for xdf, objs in sorted(byx.items()):
        path = os.path.join(X.XDFDIR, xdf); x = open(path, encoding='latin-1', newline='').read()
        nl = '\r\n' if '\r\n' in x else '\n'
        where = {u: (k, s, e) for u, k, s, e in blocks(x)}
        edits, appended = {}, []
        for uid, l in objs.items():
            if uid not in where:
                rep = [d for o, d in l if o == 'replace']
                if rep: appended.append(rep[0]); log.append(dict(xdf=xdf, uid=uid, op='new object', detail=re.search(r'<title>(.*?)</title>', rep[0]).group(1)[:80]))
                else: log.append(dict(xdf=xdf, uid=uid, op='skipped', detail='uid not found'))
                continue
            k, s, e = where[uid]; b = x[s:e]; done = []
            if any(o == 'remove' for o, d in l):
                edits[s] = (e, None); log.append(dict(xdf=xdf, uid=uid, op='remove', detail=re.search(r'<title>(.*?)</title>', b).group(1)[:60] + ' | ' + [d for o, d in l if o == 'remove'][0][:120])); continue
            for o, d in l:
                if o == 'replace': b = d.replace('\r\n', '\n').replace('\n', nl); done.append('replaced (re-laid out)')
                elif o == 'move':
                    old, new, why = d; ch = []
                    for pt, a in old.items():
                        if pt not in new or new[pt].lower() == a.lower(): continue
                        sp = F.part_span(b, 'XDFCONSTANT' if k != 'XDFTABLE' else k, pt)
                        if not sp: continue
                        seg = b[sp[0]:sp[1]]; pat = re.compile(r'(mmedaddress=")%s(")' % re.escape(a), re.I)
                        if pat.search(seg):
                            b = b[:sp[0]] + pat.sub(lambda m: m.group(1) + new[pt] + m.group(2), seg, count=1) + b[sp[1]:]; ch.append('%s %s->%s' % (pt, a, new[pt]))
                    if ch: b = note(b, 'Moved (%s): %s.' % (', '.join(ch), why)); done.append('moved ' + ', '.join(ch))
                    else: done.append('move not found as written')
                elif o == 'conv':
                    pt, c, why = d; sp = F.part_span(b, 'XDFCONSTANT' if k != 'XDFTABLE' else k, pt)
                    if not sp: done.append('conv part missing'); continue
                    seg = b[sp[0]:sp[1]]; em = re.search(r'<EMBEDDEDDATA([^>]*)/>', seg); at = em.group(1); was = []
                    if 'signed' in c:
                        tf = re.search(r'mmedtypeflags="(0x[0-9A-Fa-f]+)"', at); f0 = int(tf.group(1), 16) if tf else 0
                        f1 = (f0 | 1) if c['signed'] == '1' else (f0 & ~1)
                        if f1 != f0:
                            at = re.sub(r'mmedtypeflags="0x[0-9A-Fa-f]+"', 'mmedtypeflags="0x%X"' % f1, at) if tf else ' mmedtypeflags="0x%X"' % f1 + at
                            was.append('%s (was %s)' % ('signed' if f1 & 1 else 'unsigned', 'signed' if f0 & 1 else 'unsigned'))
                    if 'bits' in c:
                        bm = re.search(r'mmedelementsizebits="(\d+)"', at)
                        if bm and bm.group(1) != c['bits']: at = at.replace(bm.group(0), 'mmedelementsizebits="%s"' % c['bits']); was.append('%s bit (was %s)' % (c['bits'], bm.group(1)))
                    seg = seg[:em.start(1)] + at + seg[em.end(1):]
                    if 'eq' in c:
                        mm = re.search(r'<MATH equation="([^"]*)"', seg)
                        if mm and mm.group(1) != c['eq']:
                            lo, ln = X.lin_of(mm.group(1)), X.lin_of(c['eq'])
                            if not (lo and ln and abs(lo[0] - ln[0]) < 1e-9 * abs(ln[0]) and abs(lo[1] - ln[1]) < 1e-9):
                                seg = seg[:mm.start(1)] + c['eq'] + seg[mm.end(1):]; was.append('%s (was %s)' % (c['eq'], mm.group(1)))
                    if was:
                        b = b[:sp[0]] + seg + b[sp[1]:]; b = note(b, '%s: %s, shown by the code (%s; round6 F).' % ('value' if pt == 'z' else pt + ' axis', ', '.join(was), why[:120]))
                        done.append('conv ' + ', '.join(was))
                elif o == 'rename':
                    nt, why = d; tm = re.search(r'<title>(.*?)</title>', b, re.S); old = tm.group(1)
                    nt = esc(nt)
                    b = b[:tm.start(1)] + nt + b[tm.end(1):]; b = note(b, 'Renamed from "%s": %s.' % (old[:80], why[:200])); done.append('renamed %s -> %s' % (old.split(' - ')[0], nt.split(' - ')[0]))
                elif o == 'note': b = note(b, d); done.append('note: ' + d[:60])
            edits[s] = (e, b); log.append(dict(xdf=xdf, uid=uid, op='edit', detail='; '.join(done)))
        out, pos = [], 0
        for s in sorted(edits):
            e, b = edits[s]
            if b is None:                                   # drop the block and its line
                ls = x.rfind('\n', 0, s) + 1
                if x[ls:s].strip() == '': s = ls
                le = x.find('\n', e)
                if le != -1 and x[e:le].strip() == '': e = le + 1
                out.append(x[pos:s]); pos = e; continue
            out.append(x[pos:s]); out.append(b); pos = e
        out.append(x[pos:]); y = ''.join(out)
        if appended:
            i = y.rindex('</XDFFORMAT>'); y = y[:i] + ''.join('  ' + a.replace('\r\n', '\n').replace('\n', nl) + nl for a in appended) + y[i:]
        open(path, 'w', encoding='latin-1', newline='').write(y)
        print(xdf, 'edits', len(edits), 'new', len(appended))
    with open(sys.argv[1], 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=['xdf', 'uid', 'op', 'detail'], lineterminator='\n'); w.writeheader(); w.writerows(log)
    print(collections.Counter(l['op'] for l in log))


if __name__ == '__main__':
    main()
