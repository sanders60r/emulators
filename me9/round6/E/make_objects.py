"""Round 6 / E: build E.csv and the replacement XDFTABLE elements from the proofs.

make_objects.py WORKDIR
  WORKDIR holds klprd_<PROG>.json (prove_klprd.py) and kfw.json (prove_kfw.py); the curve family is
  re-checked here with prove_curve.check. Writes
    D:\\Foundation\\emulators\\me7\\me9\\out\\round6\\E.csv
    D:\\Foundation\\emulators\\me7\\me9\\out\\round6\\E_objects\\<xdf>__<uniqueid>.xml
  and verifies every replacement: well-formed XML, parsed with xdfcheck.xdf_objects (on a copy in
  WORKDIR), values read from the image, axes strictly rising (the routines search rising axes),
  addresses/sizes as proven, the 4x4 values in TunerPro column-major order equal to the bench
  grid of the ECU routine on the real record. No XDF is touched."""
import os, sys, re, csv, json, struct
import xml.etree.ElementTree as ET
sys.path.insert(0, r'D:\Foundation\emulators\me9')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck
from edis import img
import prove_curve

OUT = r'D:\Foundation\emulators\me9\out\round6'
OBJ = os.path.join(OUT, 'E_objects')
DATE = '[17 Dec 2026] '
MAPFAM = {'ME9_C30_1X25T07_P010E500.xdf': 'P010E500', 'ME9_C30_S27442.xdf': 'P010G210',
          'ME9_P1_1X25T06_P010D600.xdf': 'P010D600', 'ME9_P1_25T_S13190.xdf': 'P010D500',
          'ME9_P1_25T_S17576.xdf': 'P010E300'}
KFW = {'ME9_C30_S27442.xdf': 'P010G210', 'ME9_V50_S04318.xdf': 'P010BB00'}
NAMES = ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL')
NMOT = dict(eq='X*0.2500000000', units='1/min', dec=0, name='nmot_w')
MIFA = dict(eq='X*0.0015258789', units='%', dec=3, name='mifa_w')


def tables(xdf):
    x = open(os.path.join(xdfcheck.XDFDIR, xdf), encoding='latin-1').read()
    for m in re.finditer(r'<XDFTABLE\b.*?</XDFTABLE>', x, re.S):
        b = m.group(0)
        t = re.search(r'<title>(.*?)</title>', b, re.S).group(1)
        yield t.split(' - ')[0].strip(), b


def head_parts(b):
    uid = re.search(r'uniqueid="([^"]+)"', b).group(1)
    flags = re.search(r'<XDFTABLE uniqueid="[^"]+"( flags="[^"]*")?', b).group(1) or ''
    title = re.search(r'<title>.*?</title>', b, re.S).group(0)
    cats = re.findall(r'<CATEGORYMEM [^>]*/>', b)
    d = re.search(r'<description>(.*?)</description>', b, re.S)
    return uid, flags, title, cats, (d.group(1) if d else '')


def cut(s, n):
    """cut escaped XML text to at most n chars without splitting an entity"""
    if len(s) <= n: return s
    s = s[:n - 6]
    if ' ' in s[-40:]: s = s[:s.rfind(' ')]
    amp = s.rfind('&')
    if amp >= 0 and ';' not in s[amp:]: s = s[:amp]
    return s.rstrip() + ' [...]'


def esc(s): return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def axis(aid, addr, bits, n, eq, units, dec, signed=False):
    return '''    <XDFAXIS id="%s" uniqueid="0x0">
      <EMBEDDEDDATA mmedtypeflags="%s" mmedaddress="0x%X" mmedelementsizebits="%d" mmedcolcount="%d" mmedmajorstridebits="0" mmedminorstridebits="0" />
      <indexcount>%d</indexcount>
      <units>%s</units>
      <outputtype>1</outputtype>
      <decimalpl>%d</decimalpl>
      <datatype>0</datatype>
      <DALINK index="0" />
      <embedinfo type="1" />
      <MATH equation="%s">
        <VAR id="X" />
      </MATH>
    </XDFAXIS>
''' % (aid, '0x1' if signed else '0x0', addr, bits, n, n, units, dec, eq)


def zaxis(addr, bits, rows, cols, eq, units, dec, flags='0x4'):
    return '''    <XDFAXIS id="z">
      <EMBEDDEDDATA mmedtypeflags="%s" mmedaddress="0x%X" mmedelementsizebits="%d" mmedrowcount="%d" mmedcolcount="%d" mmedmajorstridebits="0" mmedminorstridebits="0" />
      <units>%s</units>
      <decimalpl>%d</decimalpl>
      <outputtype>1</outputtype>
      <MATH equation="%s">
        <VAR id="X" />
      </MATH>
    </XDFAXIS>
''' % (flags, addr, bits, rows, cols, units, dec, eq)


def table(uid, flags, title, cats, desc, axes):
    return ('<XDFTABLE uniqueid="%s"%s>\n    %s%s\n    <description>%s</description>\n%s  </XDFTABLE>\n'
            % (uid, flags, title, ''.join(cats), desc, ''.join(axes)))


def old_layout(b):
    parts = []
    for am in re.finditer(r'<XDFAXIS id="(\w)"(.*?)</XDFAXIS>', b, re.S):
        e = re.search(r'<EMBEDDEDDATA([^>]*)/>', am.group(2)); a = dict(re.findall(r'(\w+)="([^"]*)"', e.group(1)))
        eq = re.search(r'<MATH equation="([^"]*)"', am.group(2))
        if 'mmedaddress' not in a:
            parts.append('%s none' % am.group(1)); continue
        cnt = int(a.get('mmedrowcount', '1') or 1) * int(a.get('mmedcolcount', '1') or 1)
        parts.append('%s %s %s%s x%d %s' % (am.group(1), a['mmedaddress'], 's' if int(a.get('mmedtypeflags', '0'), 16) & 1 else 'u',
                                            a.get('mmedelementsizebits', '8'), cnt, eq.group(1) if eq else 'X'))
    return '; '.join(parts)


def var_text(s, reg):
    src = s[reg]
    if 'nmot_w' in src: return NMOT, 'nmot_w (lhz %s)' % src.split()[1]
    v = s.get(reg + '_var') or []
    ram = re.search(r'(8[0-9A-F]{5})', src).group(1)
    return MIFA, 'RAM %s = mifa_w copy (%s)' % (ram, v[0] if v else '?')


def build_klprd(xdf, prog, proofs, rows, verify):
    P = proofs[prog]
    for name, b in tables(xdf):
        if name not in NAMES: continue
        r = P[name]; s = r['sites'][0]
        uid, flags, title, cats, odesc = head_parts(b)
        rec = r['rec']; xa, ya, za = rec + 4, rec + 12, rec + 20
        cx, tx = var_text(s, 'r4'); cy, ty = var_text(s, 'r5')
        old = old_layout(b)
        what = ('4x4 map, not a curve: ECU code reads an inline record at 0x%X (u16 nx=4, u16 ny=4, x 4*u16, y 4*u16, 16*u16 values, '
                'x-major = column-major) via 0x%X (lookup 0x%X). x = %s, y = %s, both u16 unsigned; values u16 X (raw, A2L dez; all 0 here). '
                'Old XDF "z" was the y breakpoints. Old: %s. ' % (rec, s['bl'], s['target'], cx['name'] + ' ' + cx['eq'], cy['name'] + ' ' + cy['eq'], old))
        desc = esc(DATE) + esc(what)
        desc = cut(desc + odesc, 1000)
        axes = [axis('x', xa, 16, 4, cx['eq'], cx['units'], cx['dec']), axis('y', ya, 16, 4, cy['eq'], cy['units'], cy['dec']),
                zaxis(za, 16, 4, 4, 'X', '-', 0)]
        xml = table(uid, flags, title, cats, desc, axes)
        bench = s['bench']
        ev = ('%s: record 0x%X hdr u16 4,4 (next record hdr %s at +0x34); site %X builds 0x%X -> bl %X -> routine %X (identical to E500 10DDE8: %s; '
              'interp %X identical to 10CF14: %s; lhz breakpoints, cmpw on zero-extended -> unsigned; values lhz, index ix*ny+iy); '
              'r4 (axis0/x) = %s; r5 (axis1/y) = %s; bench (ECU routine, synthetic record with the real axes, 16 distinct values): grid %d/16 = v[ix*4+iy], '
              'midpoints %s/%s; real record at its grid = %s (stored values %s). x %s, y %s. Old: %s' % (
                  prog, rec, r['next_hdr'], s['site'], 0x400000 + rec, s['target'], s['target'], s['same_routine_as_E500_10DDE8'],
                  s['interp'], s['same_interp_as_E500_10CF14'], tx, ty, bench['grid_ok'], bench['mid_axis0'], bench['mid_axis1'],
                  'all 0' if not any(bench['real_record_grid']) else bench['real_record_grid'], 'all 0' if not any(r['v']) else r['v'],
                  r['x'], r['y'], old))
        rows.append(dict(xdf=xdf, uniqueid=uid, title=name, action='replace_object', evidence=ev))
        verify.append((xdf, uid, name, xml, prog, dict(x=(xa, 16, False, 4), y=(ya, 16, False, 4), z=(za, 16, False, 16)),
                       bench['real_record_grid']))


def build_kfw(xdf, prog, K, rows, verify):
    r = K[prog]
    for name, b in tables(xdf):
        if name != 'KFWKSTAB': continue
        uid, flags, title, cats, odesc = head_parts(b)
        old = old_layout(b)
        ye = re.search(r'<XDFAXIS id="y".*?<MATH equation="([^"]*)"', b, re.S).group(1)
        ze = re.search(r'<XDFAXIS id="z".*?<MATH equation="([^"]*)"', b, re.S).group(1)
        what = ('x axis added: tabst_w (time after start, A2L t1sxs_uw_q1) u16 unsigned X s at 0x%X, record 0x%X (u8 nx=4, u8 ny=4, x 4*u16, y 4*u8 tmst, 16*u8 values column-major); '
                'code block %X -> %X identical to the Focus RS one (A2L tabst_w/tmst). y, z unchanged. Old: %s. ' % (r['x'], r['rec'], r['site'], r['bl'], old))
        desc = cut(esc(DATE) + esc(what) + odesc, 1000)
        axes = [axis('x', r['x'], 16, 4, 'X', 's', 0), axis('y', r['y'], 8, 4, ye, 'Grad C', 2), zaxis(r['z'], 8, 4, 4, ze, '-', 4)]
        xml = table(uid, flags, title, cats, desc, axes)
        bn = r['bench']
        ev = ('%s: only call block %X (lbz r3=nx 0x%X, lbz r5=ny, r4=x 0x%X, r6=y 0x%X, r7=values 0x%X, r8=lhz RAM %X, r9=lbz RAM %X) -> routine %X: x lhz/cmpw (u16 unsigned), '
              'y lbz (u8), interp %X values lbz, index ix*ny+iy; routine+interp identical to Focus RS 107C88 whose inputs are A2L tabst_w 0x804144 (UWORD t1sxs_uw_q1 = X s) '
              'and tmst 0x8040BD (UBYTE X*0.75-48); RAM %X refs %s vs tabst_w %s, store sites same code shape: %s; record bytes identical to Focus RS 0x1C6FEC: %s; '
              'x = %s s rising; bench (ECU routine): synthetic grid %d/16 = v[ix*4+iy], real record grid = stored values column-major: %s. y (tmst X*0.75-48) and z (u8 X*0.0078125, col-major) proven unchanged. Old: %s' % (
                  prog, r['site'], r['rec'], r['x'], r['y'], r['z'], r['x_in'], r['y_in'], r['bl'], r['interp'], r['x_in'], r['x_in_refs'], r['tabst_w_refs_focus'],
                  r['x_in_store_shapes_equal_tabst_w'], r['record_equal_focus'], r['x_breakpoints'], bn['grid_ok'], bn['real_equals_values_colmajor'], old))
        rows.append(dict(xdf=xdf, uniqueid=uid, title=name, action='replace_object', evidence=ev))
        verify.append((xdf, uid, name, xml, prog, dict(x=(r['x'], 16, False, 4), y=(r['y'], 8, False, 4), z=(r['z'], 8, False, 16)), bn['real_grid']))


def check(work, item):
    xdf, uid, name, xml, prog, exp, grid = item
    root = ET.fromstring(xml)                                     # well-formed
    desc = root.find('description').text or ''
    assert desc.startswith('[17 Dec 2026] ') and len(desc) <= 1000, (name, len(desc))
    for a in root.iter('MATH'): assert len(a.get('equation')) <= 255
    for u in root.iter('units'): assert len(u.text or '') <= 63
    tmp = os.path.join(work, 'verify_%s_%s.xdf' % (os.path.splitext(xdf)[0], uid))
    open(tmp, 'w', encoding='latin-1').write('<XDFFORMAT>\n' + xml + '</XDFFORMAT>\n')
    (n, t, k, info), = list(xdfcheck.xdf_objects(tmp))
    assert n == name and k == 'XDFTABLE'
    f = img(prog); out = []
    for p, (addr, bits, sg, cnt) in exp.items():
        q = info[p]
        assert (q['addr'], q['bits'], q['signed'], q['n']) == (addr, bits, sg, cnt), (name, p, q)
        v = xdfcheck.values(f, q)
        if p in 'xy':
            assert all(b > a for a, b in zip(v, v[1:])), (name, p, v)
        out.append('%s=%s' % (p, ['%g' % x for x in v]))
    # column-major order of z equals the bench grid (ix*4+iy) in raw units
    zr = struct.unpack_from('>16' + ('H' if exp['z'][1] == 16 else 'B'), f, exp['z'][0])
    tp = [zr[c * 4 + r] for r in range(4) for c in range(4)]            # TunerPro (row=y, col=x) col-major
    grid = [grid[c * 4 + r] for r in range(4) for c in range(4)]
    assert tp == grid, (name, tp, grid)
    return '; '.join(out)


def main():
    work = sys.argv[1]
    os.makedirs(OBJ, exist_ok=True)
    proofs = {p: json.load(open(os.path.join(work, 'klprd_%s.json' % p))) for p in MAPFAM.values()}
    K = json.load(open(os.path.join(work, 'kfw.json')))
    rows, verify = [], []
    for xdf, prog in MAPFAM.items(): build_klprd(xdf, prog, proofs, rows, verify)
    for xdf, prog in prove_curve.FAM.items():
        for name, (ok, ev, info) in prove_curve.check(xdf, prog).items():
            uid = next(head_parts(b)[0] for n, b in tables(xdf) if n == name)
            rows.append(dict(xdf=xdf, uniqueid=uid, title=name, action='no_change' if ok else 'no_evidence',
                             evidence=('%s: the code reads a CURVE, as the XDF has it: ' % prog) + ev))
    for name, b in tables('ME9_FORD_FOCUS_ST_PS40C600.xdf'):
        if name in NAMES:
            rows.append(dict(xdf='ME9_FORD_FOCUS_ST_PS40C600.xdf', uniqueid=head_parts(b)[0], title=name, action='no_evidence',
                             evidence='no Focus ST (PS40C600) image in the archive; its addresses sit at the Focus RS curve records (x at rec+2, z at x+8), the curve family, not checked by code'))
    for xdf, prog in KFW.items(): build_kfw(xdf, prog, K, rows, verify)
    for item in verify:
        res = check(work, item)
        xdf, uid = item[0], item[1]
        open(os.path.join(OBJ, '%s__%s.xml' % (xdf, uid)), 'w', encoding='latin-1', newline='\r\n' if b'\r\n' in open(os.path.join(xdfcheck.XDFDIR, xdf), 'rb').read(4000) else '\n').write(item[3])
        for r in rows:
            if r['xdf'] == xdf and r['uniqueid'] == uid: r['evidence'] += ' | verified replacement (xdf_objects parse, image values): ' + res
        print('OK', xdf, uid, item[2], res)
    with open(os.path.join(OUT, 'E.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, ['xdf', 'uniqueid', 'title', 'action', 'evidence']); w.writeheader(); w.writerows(rows)
    print(len(rows), 'rows', sum(r['action'] == 'replace_object' for r in rows), 'replacements')


if __name__ == '__main__':
    main()
