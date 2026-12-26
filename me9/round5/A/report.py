"""Round 5 / A: verdicts from the analyze.py results -> out/round5/A.csv
    python report.py PKL ... [--csv OUT] [--review]
verdict per disputed part:
  fix            code proves an attribute (element size, sign, factor/offset) different from the XDF
  proven_current every disputed attribute is shown by code to be what the XDF has
  no_evidence    otherwise (evidence column says what was seen)
"""
import sys, os, re, csv, pickle, argparse, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
OVR = os.path.join(HERE, 'manual.csv')


def lin(eq):
    e = eq.replace('^', '**')
    if re.search(r'[A-DF-WYZa-df-wyz_]', e.replace('X', '')): return None
    try:
        f = lambda x: eval(e.replace('X', '(%r)' % x), {'__builtins__': {}})
        y0, y1, y2 = f(0.0), f(1.0), f(2.0)
    except Exception:
        return None
    if abs((y2 - y1) - (y1 - y0)) > 1e-9 * max(1, abs(y1 - y0)): return None
    return (y1 - y0, y0)


def disputed_attrs(txt):
    a = set()
    if ' bit, A2L' in txt: a.add('size')
    if re.search(r'\b(un)?signed, A2L', txt): a.add('sign')
    if '=' in txt or 'not linear' in txt: a.add('factor')
    return a


import functools
A2L = r'D:\Foundation\ECU_File_Archive\A2L Files\ME9\_Software not named\focus.a2l'
UCLASS = {'1/min': 'rpm', 'U/min': 'rpm', 's': 'time', 'ms': 'time', 'us': 'time', 'min': 'time', 'Grad C': 'temp',
          'Grad KW': 'angle', 'hPa': 'pressure', 'kPa': 'pressure', 'km/h': 'speed', 'V': 'voltage', 'kg/h': 'massflow',
          'Nm': 'torque', 'g': 'mass', 'kg': 'mass', 'mg/s': 'massflow2', '1/min/s': 'rpmgrad', '%DK': 'throttle', 'mm': 'length',
          'km': 'length', 'm': 'length', 'l': 'volume', 'Ohm': 'resistance', 'A': 'current', 'kW': 'power'}


@functools.lru_cache(None)
def a2l_units():
    t = open(A2L, encoding='latin-1').read()
    cu = {}
    for m in re.finditer(r'/begin COMPU_METHOD(.*?)/end COMPU_METHOD', t, re.S):
        tk = re.findall(r'"[^"]*"|\S+', m.group(1)); cu[tk[0]] = tk[4].strip('"')
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    import xdfcheck
    cm, rl, ap, ch = xdfcheck.a2l(A2L)
    def part_conv(name, part):
        c = ch.get(name)
        if not c: return None
        if part == 'z': return c['conv']
        i = 0 if part == 'x' else 1
        if i >= len(c['axes']): return None
        a = c['axes'][i]
        if a['kind'] == 'COM_AXIS' and a['ref'] in ap: return ap[a['ref']]['conv']
        return a['conv']
    return cu, part_conv


def unit_clash(x, ev):
    """the A2L unit of the characteristic part vs the unit of the RAM variables the code relates it to"""
    cu, part_conv = a2l_units()
    pc = part_conv(x['name'], x['part'])
    if not pc: return None
    u0 = UCLASS.get(cu.get(pc, ''))
    if not u0: return None
    for conv in set(re.findall(r'\[[SU](?:BYTE|WORD|LONG) (\S+)\]', ev)):
        uu = cu.get(conv, '')
        u1 = UCLASS.get(uu) or ('dimensionless' if uu in ('-', '', '%') else None)
        if u1 and u1 != u0: return '%s (%s) related to a %s variable (%s)' % (u0, pc, u1, conv)
    return None


def verdict(x):
    pr, df, op, peq, ev = x['res']
    want = disputed_attrs(x['wrong'])
    clash = unit_clash(x, ev) if 'factor' in pr + df else None
    if clash:
        # the code relates it to a quantity of another kind than its name says: the XDF object at
        # this address, or the RAM name placement, is doubtful -> factor not taken as proven
        pr = [a for a in pr if a != 'factor']; df = [a for a in df if a != 'factor']
        ev = 'UNIT CLASH: A2L %s; factor not taken | %s' % (clash, ev)
        peq = peq.split(' ')[0] + ' ?'
    if df:
        v = 'fix'
    elif want and want <= set(pr):
        v = 'proven_current'
    else:
        v = 'no_evidence'
    t, eq = peq.split(' ', 1)
    if eq == '?':
        eq = '%s (factor not shown by code)' % x['cur'] if 'factor' in want or v == 'fix' else x['cur']
    if v == 'no_evidence': peq2 = ''
    else: peq2 = '%s %s' % (t, eq)
    shown = 'shown: %s' % ','.join(pr + df) if (pr or df) else 'nothing shown'
    return v, peq2, '%s; %s | %s' % (shown, ('differs: ' + ','.join(df)) if df else 'no difference', ev)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('pkl', nargs='+'); ap.add_argument('--csv'); ap.add_argument('--review', action='store_true')
    a = ap.parse_args()
    rows = []
    for p in a.pkl: rows += pickle.load(open(p, 'rb'))
    ovr = {}
    if os.path.exists(OVR):
        for r in csv.DictReader(open(OVR, encoding='utf-8')): ovr[(r['xdf'], r['name'], r['part'])] = r
    out = []
    for x in rows:
        v, peq, ev = verdict(x)
        cur = x['cur']; t = ('S' if x['info']['signed'] else 'U') + {8: 'BYTE', 16: 'WORD', 32: 'LONG'}[x['info']['bits']]
        r = dict(xdf=x['xdf'], name=x['name'], part=x['part'], current_eq='%s %s' % (t, cur), proven_eq=peq, verdict=v, evidence=ev)
        o = ovr.get((x['xdf'], x['name'], x['part']))
        if o:
            r.update(proven_eq=o['proven_eq'], verdict=o['verdict'], evidence=o['evidence'])
        out.append(r)
    c = collections.Counter(r['verdict'] for r in out); print(c)
    by = collections.defaultdict(collections.Counter)
    for r in out: by[r['xdf']][r['verdict']] += 1
    for k, v in sorted(by.items()): print(k, dict(v))
    if a.review:
        for r in out:
            if r['verdict'] != 'no_evidence': print(r['xdf'][4:22], r['name'], r['part'], r['current_eq'], '=>', r['verdict'], r['proven_eq'], '|', r['evidence'][:260])
    if a.csv:
        os.makedirs(os.path.dirname(a.csv), exist_ok=True)
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=['xdf', 'name', 'part', 'current_eq', 'proven_eq', 'verdict', 'evidence'], lineterminator='\n')
            w.writeheader(); w.writerows(out)
    return out


if __name__ == '__main__':
    main()
