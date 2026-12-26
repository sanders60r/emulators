"""Round 6 F: merge the dupres.py runs with the code-read decisions of manual.py into
me9/out/round6/F.csv (manual rows replace dupres rows of the same xdf + uniqueid) and write F.md.
    python dupres.py <XDFs> --out %TEMP%/F6/<part>.csv     (5 runs in parallel, see F.md)
    python build.py %TEMP%/F6
"""
import os, re, sys, csv, glob, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manual

OUT = r'D:\Foundation\emulators\me9\out\round6'
FIELDS = ['xdf', 'uniqueid', 'title', 'action', 'part', 'old', 'new', 'evidence']


def main(src):
    auto = [r for f in sorted(glob.glob(os.path.join(src, '*.csv'))) for r in csv.DictReader(open(f, encoding='utf-8'))]
    man = manual.rows()
    mk = {(r['xdf'], r['uniqueid']) for r in man}
    rows = [r for r in auto if (r['xdf'], r['uniqueid']) not in mk] + man
    out = []
    for r in rows:
        if r['action'] == 'rename':
            q = r['new'].split(' - ')[0].strip()
            rest = r['title'].split(' - ', 1)[1].strip() if ' - ' in r['title'] else ''
            if r['evidence'].startswith('title prefix') and q.lower() in r['title'].lower():
                continue                      # 'Watchpoint - watch_addr0_h': the title already names the object
            tparts = set(re.findall(r'\b([xyz])=0x[0-9A-F]+/\d+[su]', r['evidence']))
            qparts = [set(o[4]) for o in manual.C.OBJS['FOCUS'] if o[1] == q]
            if len(tparts) > 1 and qparts and all(len(p) == 1 for p in qparts):
                # the value address is Q, but Q is a scalar and this object is a table: not a plain rename
                r['action'], r['new'] = 'flag_suspect', ''
                r['evidence'] = ('Suspect / do not use: table whose value address is the scalar %s (Focus RS: scalar), its axes are '
                                 'not %s\'s; ' % (q, q)) + r['evidence']
                out.append(r); continue
            if r['evidence'].startswith('title prefix') and rest:
                r['new'] = '%s - %s' % (q, rest)          # the object's own description, prefix replaced by its name
            elif ' - ' not in r['new']: r['new'] = '%s - %s' % (q, rest or q)
            try: r['new'] = r['new'].encode('latin-1').decode('utf-8')   # XDF text read as latin-1
            except (UnicodeEncodeError, UnicodeDecodeError): pass
            r['new'] = r['new'][:255]
        out.append(r)
    rows = out
    for r in rows:
        if r['action'] == 'rename': assert len(r['new']) <= 255 and ' - ' in r['new'], r
        r['evidence'] = ' '.join(r['evidence'].split())
    order = {a: i for i, a in enumerate(['set_address', 'set_conversion', 'rename', 'remove', 'flag_suspect', 'no_evidence', 'keep'])}
    rows.sort(key=lambda r: (r['xdf'], order[r['action']], r['uniqueid']))
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, 'F.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator='\n'); w.writeheader(); w.writerows(rows)
    c = collections.defaultdict(collections.Counter)
    for r in rows: c[r['xdf'].replace('.xdf', '')][r['action']] += 1
    acts = ['set_address', 'set_conversion', 'rename', 'remove', 'flag_suspect', 'no_evidence', 'keep']
    tab = ['| XDF | ' + ' | '.join(acts) + ' |', '|---' * (len(acts) + 1) + '|']
    for x in sorted(c): tab.append('| %s | ' % x + ' | '.join(str(c[x][a]) for a in acts) + ' |')
    md = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'F_md_template.txt'), encoding='utf-8').read()
    open(os.path.join(OUT, 'F.md'), 'w', encoding='utf-8', newline='\n').write(md.replace('@@TABLE@@', '\n'.join(tab)).replace('@@N@@', str(len(rows))))
    print(len(rows), 'rows'); print('\n'.join(tab))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ['TEMP'], 'F6'))
