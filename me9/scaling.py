"""Scaling proof for the ME9 logging channels (17 Dec 2026).

For every channel of the curated logging files (the eight P1 programs, P020G200, PS50F100) the
file's conversion (factor, offset, word, signed) is checked against:
  A  the ME9 A2Ls in the archive (a2lconv.py: Ford P050F100 'focus.a2l' and P040C600), by the
     channel's Bosch name; for id_XXXX channels by the Bosch name in the program's identifier
     table. Data type (byte / word, signed) and the linear conversion are compared.
  V  VIDA's scaling of the identifier that reads the same RAM address (ME9_*_PID_RAM.csv), when
     it is a plain linear formula.
  B  the bench (bench.json from scalebench.py): a physical input known to the bench (engine speed,
     a sensor voltage, a cam angle ...) against the converted reading.
Verdict per channel and program: proven (an independent source agrees: A2L, VIDA or bench),
wrong (an independent source disagrees; the source and the right conversion are given),
unproven (no source).
    python me9/scaling.py [--bench bench.json] --md OUT.md --csv OUT.csv
"""
import os, re, csv, sys, json, argparse, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import a2lconv

LIB = r'D:\Foundation\ME9_Logging_Library'
FOLDERS = {'P010BB00': ('ME9_20201_P010BB00', ['S04318', 'S04316']),
           'P010C900': ('ME9_1X25T05_P010C900', ['P010C900']),
           'P010CA10': ('ME9_1X25T05_P010CA10', ['S11857']),
           'P010D500': ('ME9_1X25T06_P010D500', ['S13190']),
           'P010D600': ('ME9_1X25T06_P010D600', ['P010D600']),
           'P010E300': ('ME9_1X25T07_P010E300', ['S17576']),
           'P010E500': ('ME9_1X25T07_P010E500', ['31286244']),
           'P010G210': ('ME9_1X25T09_P010G210', ['S27442']),
           'P020G200': (None, ['P020G200']),
           'PS50F100': (None, ['PS50F100'])}
REL = 2e-3


def load_file(folder):
    p = os.path.join(LIB, 'ME9 P1', folder, folder + '_Params.xml')
    x = open(p, encoding='utf-8').read()
    out = []
    for v in re.findall(r'<ECUVariable>(.*?)</ECUVariable>', x, re.S):
        g = lambda k: (re.search('<%s>(.*?)</%s>' % (k, k), v, re.S) or [None, ''])[1]
        out.append(dict(name=g('name'), desc=g('desc'), address=int(g('address'), 16),
                        word=g('word') == 'true', signed=g('signed') == 'true',
                        factor=float(g('factor')), offset=float(g('offset')), units=g('units')))
    return p, out


# Bosch names of the identifier channels with no name in the identifier tables: the Focus A2L
# measurement at the RAM address carried for the identifier (xport/PS50F100_ids.csv, 17 Dec 2026)
ID_BOSCH = {0x1892: 'rinlsu_w', 0x18DB: 'tahrlsu_w', 0x161B: 'dwnwe_w', 0x161A: 'dwnwa_w',
            0x14AB: 'tanwree_w', 0x1932: 'tanwraa_w', 0x161D: 'evz_austot', 0x1905: 'wdkdlr_w'}
REF_PIDS = list(csv.DictReader(open(os.path.join(LIB, 'ME9_1X25T07_P010E500_PID_RAM.csv'), encoding='utf-8-sig')))


def load_pids(table):
    if not table: return {}
    rows = list(csv.DictReader(open(os.path.join(LIB, table + '_PID_RAM.csv'), encoding='utf-8-sig')))
    by = {}
    for r in rows:
        if r['RAM address']: by.setdefault(int(r['RAM address'], 16), []).append(r)
    return by


def vida_linear(s):
    """'x*100/65536' -> (factor, offset); None for bit masks, tables, text."""
    s = s.replace(' ', '')
    if not s.startswith('x') or '&' in s or '>>' in s: return None
    m = re.fullmatch(r'x((?:[*/][0-9.]+)*)([+-][0-9.]+)?', s)
    if not m: return None
    f = 1.0
    for op, n in re.findall(r'([*/])([0-9.]+)', m.group(1)):
        f = f * float(n) if op == '*' else f / float(n)
    return f, float(m.group(2) or 0)


def close(a, b):
    return abs(a - b) <= REL * max(abs(a), abs(b), 1e-9)


def check(prog, ch, pids, bench):
    res = dict(program=prog, name=ch['name'], address='0x%X' % ch['address'],
               file_conv='%s x %.10g %+g' % ('word' if ch['word'] else 'byte', ch['factor'], ch['offset']),
               file_signed=ch['signed'], units=ch['units'])
    ev, bad = [], []
    # A2L, by name (id_XXXX: the identifier table's Bosch name)
    names = [ch['name']]
    rows = pids.get(ch['address'], [])
    m = re.fullmatch(r'id_([0-9A-Fa-f]{4})', ch['name'])
    if m:                                    # identifier channel: its row in the P1 tables
        rows = [r for r in REF_PIDS if int(r['PID'], 16) == int(m.group(1), 16)][:1]
        if int(m.group(1), 16) in ID_BOSCH: names.append(ID_BOSCH[int(m.group(1), 16)])
    for r in rows:
        if r.get('Bosch name'): names.append(r['Bosch name'])
    seen = False
    for n in dict.fromkeys(names):
        for f, e in a2lconv.lookup(n):
            seen = True
            size, sg = a2lconv.SIZE.get(e['dtype'], (None, None))
            want_word = size == 2
            lin = e['lin']
            tag = 'A2L %s %s %s %s' % (f.split()[0], e['name'], e['dtype'], e['conv'])
            if size not in (1, 2) or lin is None:
                ev.append(tag + ' (not linear / not byte-word: not compared)'); continue
            okw = want_word == ch['word']
            oks = sg == ch['signed']
            okc = close(lin[0], ch['factor']) and abs(lin[1] - ch['offset']) < 1e-3 + REL * abs(lin[1])
            # a channel that logs the high byte of a word variable, or a bit field, is not comparable
            if okw and okc:
                ev.append(tag + ' agrees' + ('' if oks else ' (sign differs: A2L %s)' % ('signed' if sg else 'unsigned')))
                if not oks: bad.append('signed should be %s (A2L %s)' % (str(sg).lower(), e['dtype']))
            elif okw and e['unit'] and e['unit'] != ch['units'] and e['unit'] in ('V', 'mV'):
                ev.append(tag + ' gives the sensor voltage (%s x %.10g); the file converts to %s' % (e['unit'], lin[0], ch['units']))
            else:
                bad.append('%s: %s x %.10g %+g%s' % (tag, 'word' if want_word else 'byte', lin[0], lin[1],
                                                     '' if oks else ', %s' % ('signed' if sg else 'unsigned')))
            break   # first A2L that has it decides; the second is the same Bosch quantisation
    # VIDA (programs with no identifier table: the P1 row of the same Bosch name)
    if not rows and not pids:
        rows = [r for r in REF_PIDS if r['Bosch name'].lower() == ch['name'].lower() and r['RAM address']][:1]
    for r in rows:
        vl = vida_linear(r.get('VIDA scaling (x = raw)', ''))
        if vl is None: continue
        if r.get('Unit', '').strip() == 's' and ch['units'] == 'ms': vl = (vl[0] * 1000, vl[1] * 1000)
        vword = r['RAM access'] == 'word'
        tag = 'VIDA %s %s %s' % (r['PID'], r['Bosch name'], r['VIDA scaling (x = raw)'])
        if vword == ch['word'] and close(vl[0], ch['factor']) and abs(vl[1] - ch['offset']) < 1e-3 + REL * abs(vl[1]):
            ev.append(tag + ' agrees')
        elif vword != ch['word']:
            ev.append(tag + ' (%s access: not compared)' % r['RAM access'])
        else:
            bad.append('%s: x %.10g %+g' % (tag, vl[0], vl[1]))
    # bench
    for b in bench.get(prog, {}).get(ch['name'], []):
        (ev if b['ok'] else bad).append('bench: ' + b['text'])
    res['evidence'] = '; '.join(ev); res['disagree'] = '; '.join(bad)
    agree = [e for e in ev if 'agrees' in e or e.startswith('bench')]
    res['verdict'] = 'wrong' if bad and not any(e.startswith('A2L') and 'agrees' in e for e in ev) and \
        any(b.startswith('A2L') or b.startswith('bench') for b in bad) else \
        ('conflict' if bad and agree else ('proven' if agree else ('wrong' if bad else 'unproven')))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bench'); ap.add_argument('--md'); ap.add_argument('--csv')
    a = ap.parse_args()
    bench = json.load(open(a.bench)) if a.bench else {}
    out = []
    for prog, (table, folders) in FOLDERS.items():
        pids = load_pids(table)
        for folder in folders:
            p = os.path.join(LIB, 'ME9 P1', folder, folder + '_Params.xml')
            if not os.path.exists(p): continue
            for ch in load_file(folder)[1]:
                r = check(prog, ch, pids, bench); r['file'] = folder; out.append(r)
    if a.md: write_md(out, a.md)
    if a.csv:
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), lineterminator='\n'); w.writeheader(); w.writerows(out)
    from collections import Counter
    print(Counter(r['verdict'] for r in out))
    return out


def write_md(out, path):
    from collections import Counter, defaultdict
    by = defaultdict(list)
    for r in out: by[r['name']].append(r)
    c = Counter(r['verdict'] for r in out)
    L = ['# ME9 logging channels: scaling proof (17 Dec 2026)', '',
         'Made by `me9/scaling.py --bench` (A2L, VIDA, bench; see its docstring) over the curated files of the',
         'eight P1 programs, P020G200 and PS50F100: %d channel rows, %d names.' % (len(out), len(by)), '',
         '| verdict | rows |', '|---|---|'] + ['| %s | %d |' % kv for kv in sorted(c.items())] + ['',
         'A2L = the Ford ME9 A2Ls in the archive (focus.a2l, project P050F100; P040C600), same Bosch names and',
         'quantisations as the Volvo programs. VIDA = the identifier tables\' scaling at the same RAM address.',
         'Bench = physical input the bench applies against the converted reading (scalebench.py).', '',
         '| channel | file conversion | programs | verdict | evidence (first program) | disagreement |', '|---|---|---|---|---|---|']
    for n, rs in sorted(by.items(), key=lambda kv: kv[0].lower()):
        v = Counter(r['verdict'] for r in rs)
        ev = rs[0]['evidence'].replace('|', '/'); dis = '; '.join(sorted({r['disagree'] for r in rs if r['disagree']})).replace('|', '/')
        L.append('| %s | %s%s | %d | %s | %s | %s |' % (n, rs[0]['file_conv'], ' signed' if rs[0]['file_signed'] else '', len(rs),
                 ', '.join('%s %d' % kv for kv in v.items()), ev[:300], dis[:200]))
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
