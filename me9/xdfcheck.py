"""ME9 XDF conversion proof (17 Dec 2026): every table and constant of the ME9 XDFs whose name is
a Bosch characteristic in the Ford ME9 A2Ls is checked for
  - value: element size, sign, linear conversion (factor, offset) of the A2L's COMPU_METHOD and
    the data type of its RECORD_LAYOUT (FNC_VALUES);
  - each stored axis (EMBEDDEDDATA with an address): the same for the A2L axis (STD_AXIS: the
    record layout's AXIS_PTS_X / _Y type and the AXIS_DESCR conversion; COM_AXIS: the AXIS_PTS
    object's). The XDF's x axis is compared with the A2L's first axis and y with the second; a
    swapped pair is reported as such.
Not linear (tables, verbal), ASCII, and bit-mask objects are not compared.
    python me9/xdfcheck.py [XDF ...] --md OUT.md --csv OUT.csv
"""
import os, re, sys, csv, glob, argparse, functools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import a2lconv

XDFDIR = r'D:\Foundation\Sanders_Auto_XDF_Picker\XDF_definitions'
SIZE = {'UBYTE': (8, False), 'SBYTE': (8, True), 'UWORD': (16, False), 'SWORD': (16, True),
        'ULONG': (32, False), 'SLONG': (32, True), 'FLOAT32_IEEE': (32, None)}
REL = 2e-3
A2LPART = {}


def toks(b): return re.findall(r'"(?:[^"\\]|\\.)*"|\S+', b)


@functools.lru_cache(None)
def a2l(path):
    t = open(path, encoding='latin-1').read()
    cm = {}
    for m in re.finditer(r'/begin COMPU_METHOD(.*?)/end COMPU_METHOD', t, re.S):
        tk = toks(m.group(1)); name, kind = tk[0], tk[2]
        c = re.search(r'COEFFS((?:\s+\S+){6})', m.group(1))
        lin = None
        if kind == 'RAT_FUNC' and c:
            a, b, cc, d, e, f = map(float, c.group(1).split())
            if a == 0 and d == 0 and e == 0 and b: lin = (f / b, -cc / b)
        elif kind == 'IDENTICAL': lin = (1.0, 0.0)
        cm[name] = (kind, lin)
    rl = {}
    for m in re.finditer(r'/begin RECORD_LAYOUT\s+(\S+)(.*?)/end RECORD_LAYOUT', t, re.S):
        d = {}
        for k, dt in re.findall(r'(FNC_VALUES|AXIS_PTS_X|AXIS_PTS_Y)\s+\d+\s+(\S+)', m.group(2)): d[k] = dt
        rl[m.group(1)] = d
    ap = {}
    for m in re.finditer(r'/begin AXIS_PTS(.*?)/end AXIS_PTS', t, re.S):
        tk = toks(m.group(1))
        ap[tk[0]] = dict(addr=int(tk[2], 16), layout=tk[4], conv=tk[6])
    ch = {}
    for m in re.finditer(r'/begin CHARACTERISTIC(.*?)/end CHARACTERISTIC', t, re.S):
        body = m.group(1); tk = toks(body)
        if len(tk) < 7 or not tk[3].startswith('0x'): continue
        axes = []
        for am in re.finditer(r'/begin AXIS_DESCR(.*?)/end AXIS_DESCR', body, re.S):
            at = toks(am.group(1))
            ref = re.search(r'AXIS_PTS_REF\s+(\S+)', am.group(1))
            axes.append(dict(kind=at[0], conv=at[2], n=int(at[3]), ref=ref.group(1) if ref else None))
        ch[tk[0]] = dict(type=tk[2], addr=int(tk[3], 16), layout=tk[4], conv=tk[6], axes=axes,
                         bitmask='BIT_MASK' in body)
    return cm, rl, ap, ch


def lin_of(eq):
    """XDF MATH equation in X -> (factor, offset) if linear, else None."""
    e = eq.replace('^', '**')
    if re.search(r'[A-WYZa-wyz_]', e.replace('X', '')): return None
    try:
        f = lambda x: eval(e.replace('X', '(%r)' % x), {'__builtins__': {}})
        y0, y1, y2 = f(0.0), f(1.0), f(2.0)
    except Exception:
        return None
    if abs((y2 - y1) - (y1 - y0)) > 1e-9 * max(1, abs(y1 - y0)): return None
    return (y1 - y0, y0)


def xdf_objects(path):
    x = open(path, encoding='latin-1').read()
    for kind in ('XDFTABLE', 'XDFCONSTANT'):
        for m in re.finditer(r'<%s\b.*?</%s>' % (kind, kind), x, re.S):
            b = m.group(0)
            title = re.search(r'<title>(.*?)</title>', b, re.S).group(1).strip()
            name = title.split(' - ')[0].strip()
            parts = {}
            if kind == 'XDFCONSTANT':
                parts['z'] = b
            else:
                for am in re.finditer(r'<XDFAXIS id="(\w)"(.*?)</XDFAXIS>', b, re.S): parts[am.group(1)] = am.group(2)
            info = {}
            for k, ab in parts.items():
                e = re.search(r'<EMBEDDEDDATA([^>]*)/>', ab)
                if not e: continue
                attrs = dict(re.findall(r'(\w+)="([^"]*)"', e.group(1)))
                if 'mmedaddress' not in attrs: continue
                eq = re.search(r'<MATH equation="([^"]*)"', ab)
                cnt = int(attrs.get('mmedrowcount', '1') or 1) * int(attrs.get('mmedcolcount', '1') or 1)
                ic = re.search(r'<indexcount>(\d+)</indexcount>', ab)
                if k != 'z' and ic: cnt = int(ic.group(1))
                info[k] = dict(addr=int(attrs['mmedaddress'], 16), bits=int(attrs.get('mmedelementsizebits', '8')), n=cnt,
                               lsb=bool(int(attrs.get('mmedtypeflags', '0'), 16) & 2),
                               signed=bool(int(attrs.get('mmedtypeflags', '0'), 16) & 1),
                               eq=eq.group(1) if eq else 'X')
            yield name, title, kind, info


def compare(part, xinfo, dtype, conv, cm, keep=None):
    """'' when the XDF part agrees with the A2L, else what differs."""
    out = []
    if keep is not None: keep[part] = (SIZE.get(dtype, (None, None)), cm.get(conv, (None, None))[1], conv)
    size, sg = SIZE.get(dtype, (None, None))
    if size and xinfo['bits'] != size: out.append('%d bit, A2L %s' % (xinfo['bits'], dtype))
    if sg is not None and xinfo['signed'] != sg: out.append('%s, A2L %s' % ('signed' if xinfo['signed'] else 'unsigned', dtype))
    kind, lin = cm.get(conv, (None, None))
    if lin is None: return '; '.join(out), 'conversion %s %s not linear: not compared' % (conv, kind)
    xl = lin_of(xinfo['eq'])
    if xl is None: out.append('equation %r not linear, A2L %s = x * %.10g %+g' % (xinfo['eq'], conv, lin[0], lin[1]))
    elif not (abs(xl[0] - lin[0]) <= REL * abs(lin[0]) and abs(xl[1] - lin[1]) <= 1e-3 + REL * abs(lin[1])):
        out.append('%r = x * %.6g %+g, A2L %s = x * %.10g %+g' % (xinfo['eq'], xl[0], xl[1], conv, lin[0], lin[1]))
    return '; '.join(out), ''


def check_xdf(path, a2lpath):
    cm, rl, ap, ch = a2l(a2lpath)
    rows = []
    for name, title, kind, info in xdf_objects(path):
        c = ch.get(name)
        if c is None or not info: continue
        if c['type'] == 'ASCII' or c['bitmask']: continue
        lay = rl.get(c['layout'], {})
        r = dict(xdf=os.path.basename(path), name=name, type=c['type'], notes=[], wrong=[])
        keep = {}; A2LPART[(os.path.basename(path), name)] = keep
        if 'z' in info:
            w, n = compare('z', info['z'], lay.get('FNC_VALUES'), c['conv'], cm, keep)
            if w: r['wrong'].append('value: ' + w)
            if n: r['notes'].append('value: ' + n)
        axes = []
        for i, ax in enumerate(c['axes'][:2]):
            if ax['kind'] == 'COM_AXIS' and ax['ref'] in ap:
                p = ap[ax['ref']]; axes.append((rl.get(p['layout'], {}).get('AXIS_PTS_X'), p['conv'], ax['ref']))
            elif ax['kind'] == 'STD_AXIS':
                axes.append((lay.get('AXIS_PTS_X' if i == 0 else 'AXIS_PTS_Y'), ax['conv'], 'std'))
            else:
                axes.append(None)
        for k, i in (('x', 0), ('y', 1)):
            if k not in info or i >= len(axes) or axes[i] is None: continue
            dt, conv, src = axes[i]
            w, n = compare(k, info[k], dt, conv, cm, keep)
            if w and len(axes) > 1 and axes[1 - i] is not None:
                w2, _ = compare(k, info[k], axes[1 - i][0], axes[1 - i][1], cm)
                if not w2: r['notes'].append('%s axis matches the A2L\'s other axis (x / y swapped)' % k); continue
            if w: r['wrong'].append('%s axis (%s): %s' % (k, src, w))
            if n: r['notes'].append('%s axis: %s' % (k, n))
        r['verdict'] = 'wrong' if r['wrong'] else 'proven'
        r['wrong'] = '; '.join(r['wrong']); r['notes'] = '; '.join(r['notes'])
        rows.append(r)
    return rows


def main():
    ap_ = argparse.ArgumentParser()
    ap_.add_argument('xdf', nargs='*'); ap_.add_argument('--md'); ap_.add_argument('--csv')
    a = ap_.parse_args()
    paths = a.xdf or sorted(glob.glob(os.path.join(XDFDIR, 'ME9_*.xdf')))
    out = []
    for p in paths:
        rows = check_xdf(p, a2lconv.A2LS[1] if 'FOCUS_ST' in p else a2lconv.A2LS[0])
        for r in rows: r.setdefault('physical', ''); r.setdefault('fix', [])
        physical(rows, p)
        for sa in shared_axes(p):
            rows.append(dict(xdf=os.path.basename(p), name=sa['name'], type='shared axis', notes=sa['evidence'],
                             wrong='%s axis %r should be %r' % (sa['part'], sa['eq'], sa['fix']), verdict='wrong (shared axis)',
                             physical='', fix=[(sa['part'], sa['fix'])]))
        out += rows
        from collections import Counter
        print(os.path.basename(p), Counter(r['verdict'] for r in rows))
    if a.md: write_md(out, a.md)
    if a.csv:
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), lineterminator='\n'); w.writeheader(); w.writerows(out)
    return out


# ---- second proof: the same object's physical values in the Focus RS image -------------------
# The Ford A2L's quantisation is not always the Volvo programs' (KFZW's speed axis is UWORD x 40
# rpm on the Focus, UWORD x 0.25 rpm on P010E500, both 400 ... 6520 rpm). So an object that does
# not match the A2L's conversion is read in both images: the Volvo image with the Volvo XDF, the
# Focus RS image with ME9_FORD_FOCUS_RS_S34255.xdf (itself checked against focus.a2l). Same
# physical values (axes and maps of the shared B5254 engine) prove the Volvo conversion; a
# constant ratio between them shows a wrong factor.
FOCUS_BIN = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\_Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin'
FOCUS_XDF = os.path.join(XDFDIR, 'ME9_FORD_FOCUS_RS_S34255.xdf')
BINS = {'ME9_C30_1X25T07_P010E500.xdf': 'P010E500', 'ME9_C30_S27442.xdf': 'P010G210',
        'ME9_P1_1X25T05_P010C900.xdf': 'P010C900', 'ME9_P1_1X25T06_P010D600.xdf': 'P010D600',
        'ME9_P1_25T_S11857.xdf': 'P010CA10', 'ME9_P1_25T_S13190.xdf': 'P010D500',
        'ME9_P1_25T_S17576.xdf': 'P010E300', 'ME9_V50_S04318.xdf': 'P010BB00',
        'ME9_V70_S27438.xdf': r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S27438 - 3X25T00\0261209108_xRom v70.bin'}


def values(img, part):
    import struct
    n, bits = max(1, min(part['n'], 4096)), part['bits']
    if bits not in (8, 16, 32): return None
    fmt = {8: 'b', 16: 'h', 32: 'i'}[bits]
    if not part['signed']: fmt = fmt.upper()
    try:
        raw = struct.unpack_from(('<' if part['lsb'] else '>') + '%d%s' % (n, fmt), img, part['addr'])
    except struct.error:
        return None
    l = lin_of(part['eq'])
    return [x * l[0] + l[1] for x in raw] if l else None


def physical(rows, xdf):
    """Second proof for the objects that do not match the A2L (see above). Per part: the Volvo
    raw values with the XDF's equation (current) and, when size and sign agree, with the A2L's
    conversion (candidate), against the Focus RS physical values. A scalar must match exactly
    (2 %), an axis or map in at least 80 % of its points (calibrations differ, breakpoints mostly
    not). current matches -> proven (data); only the candidate matches -> wrong (data), fix =
    the A2L conversion; neither -> unproven (the A2L's quantisation is not shown to apply)."""
    import enginerun
    progs = dict(enginerun.programs())
    b = BINS.get(os.path.basename(xdf))
    if not b: return
    img = open(progs.get(b, b), 'rb').read(); fimg = open(FOCUS_BIN, 'rb').read()
    mine = {n: info for n, t, k, info in xdf_objects(xdf)}
    ford = {n: info for n, t, k, info in xdf_objects(FOCUS_XDF)}
    def match(va, vf):
        if not va or not vf or len(va) != len(vf): return False
        ok = sum(abs(x - y) <= 0.02 * max(abs(x), abs(y)) + 1e-6 for x, y in zip(va, vf))
        return ok == len(va) if len(va) == 1 else ok >= 0.8 * len(va)
    for r in rows:
        if r['verdict'] != 'wrong': continue
        keep = A2LPART.get((os.path.basename(xdf), r['name']), {})
        res, fixes, verdicts = [], [], []
        for part in ('z', 'x', 'y'):
            tag = 'value' if part == 'z' else part + ' axis'
            if tag not in r['wrong']: continue
            a, f = mine[r['name']].get(part), ford.get(r['name'], {}).get(part)
            if not a or not f: verdicts.append('u'); continue
            va, vf = values(img, a), values(fimg, f)
            (sz, sg), lin, conv = keep.get(part, ((None, None), None, None))
            cand = None
            if lin and sz == a['bits'] and (sg is None or sg == a['signed']):
                cand = values(img, dict(a, eq='X*%r+%r' % lin))
            if match(va, vf):
                res.append('%s: same physical values as the Focus RS' % tag); verdicts.append('p')
            elif cand and match(cand, vf):
                res.append('%s: with the A2L conversion %s (x * %.10g %+g) the values equal the Focus RS (%s vs %s)' %
                           (tag, conv, lin[0], lin[1], fmtv(cand[0]), fmtv(vf[0])))
                fixes.append((part, lin)); verdicts.append('w')
            else:
                verdicts.append('u')
        r['physical'] = '; '.join(res); r['fix'] = fixes
        if verdicts and all(v == 'p' for v in verdicts): r['verdict'] = 'proven (data)'
        elif 'w' in verdicts: r['verdict'] = 'wrong (data)'
        else: r['verdict'] = 'unproven'


def shared_axes(xdf):
    """Axes stored once and used by several objects (same address, size) but given different
    equations in the same XDF. Each equation is applied to the Volvo axis and compared with the
    Focus RS physical breakpoints of the same objects (the shared group axes, SNM16ZUUW etc.,
    have the same physical points on both engines); the equation that matches is the fix for the
    others. -> [dict(name, part, addr, eq, fix, evidence)]"""
    import enginerun, collections
    b = BINS.get(os.path.basename(xdf))
    if not b: return []
    img = open(dict(enginerun.programs()).get(b, b), 'rb').read(); fimg = open(FOCUS_BIN, 'rb').read()
    objs = list(xdf_objects(xdf))
    ford = {n: info for n, t, k, info in xdf_objects(FOCUS_XDF)}
    by = collections.defaultdict(list)
    for n, t, k, info in objs:
        for part in ('x', 'y'):
            if part in info and info[part]['n'] >= 3 and info[part]['addr'] != info.get('z', {}).get('addr'): by[(info[part]['addr'], info[part]['bits'])].append((n, part, info[part]))
    out = []
    for (addr, bits), users in by.items():
        eqs = {u[2]['eq'] for u in users}
        if len(eqs) < 2: continue
        good = set()
        for eq in eqs:
            for n, part, a in users:
                f = ford.get(n, {}).get(part)
                if not f or f['n'] != a['n']: continue
                va, vf = values(img, dict(a, eq=eq)), values(fimg, f)
                if va and vf and sum(abs(x - y) <= 0.02 * max(abs(x), abs(y)) + 1e-6 for x, y in zip(va, vf)) >= 0.8 * len(va):
                    good.add(eq); break
        if len(good) != 1: continue
        fix = good.pop()
        ex = [u for u in users if u[2]['eq'] == fix][0][0]
        for n, part, a in users:
            if a['eq'] != fix and values(img, a):
                out.append(dict(name=n, part=part, addr='0x%X' % addr, eq=a['eq'], fix=fix,
                                evidence='axis at 0x%X shared with %s; with %r its points equal the Focus RS breakpoints, with %r they are %s ... %s'
                                         % (addr, ex, fix, a['eq'], fmtv(values(img, a)[0]), fmtv(values(img, a)[-1]))))
    return out


def write_md(out, path):
    from collections import Counter, defaultdict
    L = ['# ME9 XDFs: conversion proof (17 Dec 2026)', '',
         'Made by `me9/xdfcheck.py` (method in its docstring). Every table / constant whose name is a',
         'characteristic in the Ford ME9 A2Ls (focus.a2l = P050F100, Focus RS family; P040C600 for the',
         'Focus ST XDF) is compared with the A2L: element size, sign, linear conversion of value and',
         'stored axes. Where the Volvo XDF differs, the object is read in its Volvo image and in the',
         'Focus RS image (Focus RS XDF): the physical values decide. Shared axes given different',
         'equations in the same XDF are settled the same way.', '',
         '| XDF | proven (A2L) | proven (data) | wrong (data) | wrong (shared axis) | wrong (A2L, same software) | unproven |', '|---|---|---|---|---|---|---|']
    by = defaultdict(Counter)
    for r in out: by[r['xdf']][r['verdict']] += 1
    for x, c in by.items():
        L.append('| %s | %d | %d | %d | %d | %d | %d |' % (x, c['proven'], c['proven (data)'], c['wrong (data)'], c['wrong (shared axis)'], c['wrong'], c['unproven']))
    L += ['', '"unproven": the A2L\'s conversion differs and the Volvo values match the Focus RS with',
          'neither the XDF\'s nor the A2L\'s conversion (different calibration or a different quantisation',
          'in the Volvo software). Left as they are. Details per object: the csv next to this file.', '',
          '## Wrong, with the proven fix (first 400)', '', '| XDF | object | what is wrong | evidence |', '|---|---|---|---|']
    n = 0
    for r in out:
        if r['verdict'].startswith('wrong') and n < 400:
            n += 1
            L.append('| %s | %s | %s | %s |' % (r['xdf'].replace('.xdf', ''), r['name'], r['wrong'].replace('|', '/')[:220],
                                              (r['physical'] or r['notes']).replace('|', '/')[:260]))
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(L) + '\n')


def fmtv(v): return '%.4g' % v


if __name__ == '__main__':
    main()
