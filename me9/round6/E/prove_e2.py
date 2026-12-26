"""Round 6 / E2: reconcile KLPRDKVSFL/OH/OL (4-point curves) with the 4x4 maps of the same images.

Finding: in every ME9 image both exist. Focus RS (A2L focus.a2l, file offsets):
  KLPRDKVSFL/OH/OL = CURVE 0x1D2D6E/7C/8E (count u8, x 4*u16 (SFL fraim_w fak_uw_b2 u16 / OH,OL oraim_w
                     rel_sw_b1536 s16), values u8 dez (SFL) / u16 dez (OH, OL)), read by curve code 1751B0..175294.
  KFKWTMP   MAP 0x1D14BE nmot_w x mifakh_w, KFMDDSLAD MAP 0x1D14F2 mifakh_w x nmot_w, KFMDDSLFA MAP 0x1D1526
                     nmot_w x mifakh_w, all KfAxUwAyUwSstxUwSstyUwWUw, values rel_uw_b100 (X*100/65536 %),
                     read by lookup 0x107004 from the block at 156428..156558 (r5 = lhz 0x803BD4 = A2L mifakh_w).
So the 4x4 records proven in E.csv are KFKWTMP / KFMDDSLAD / KFMDDSLFA, not KLPRDKVS*.

prove_e2.py WORKDIR : checks per map-family image
  - the curve record at G's address: count u8 = 4 at x-2, the only code site building it, its argument
    block (lbz r3 count, r4 rec+2, r5 rec+10), the routine's load types, the 16-instruction block
    shape before the site against the Focus RS site for the same name, record bytes vs Focus RS;
  - the 4x4 record: Focus RS map site block shape and the existing XDF objects of the proper names;
and writes out\\round6\\E2.csv + E_objects XML (replacements / new objects), verified like E.
Read-only on XDFs and images."""
import os, sys, re, csv, struct, capstone
import xml.etree.ElementTree as ET
sys.path.insert(0, r'D:\Foundation\emulators\me9')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck
from edis import img
from sites import find as find_sites
from make_objects import tables, head_parts, cut, esc, OUT, OBJ, DATE
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)

IMG = {'ME9_C30_1X25T07_P010E500.xdf': 'P010E500', 'ME9_C30_S27442.xdf': 'P010G210',
       'ME9_P1_1X25T06_P010D600.xdf': 'P010D600', 'ME9_P1_25T_S13190.xdf': 'P010D500',
       'ME9_P1_25T_S17576.xdf': 'P010E300'}
# curve x addresses from round6 G (place.py, Focus code match); checked here
CURVE_X = {'P010E500': (0x1D2A4C, 0x1D2A5A, 0x1D2A6C), 'P010G210': (0x1D24FC, 0x1D250A, 0x1D251C),
           'P010D600': (0x1D27F0, 0x1D27FE, 0x1D2810), 'P010D500': (0x1D27B8, 0x1D27C6, 0x1D27D8),
           'P010E300': (0x1D29C6, 0x1D29D4, 0x1D29E6)}
CNAMES = ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL')
FOCUS_CURVE = (0x1D2D6E, 0x1D2D7C, 0x1D2D8E)
CURVE_T = {'KLPRDKVSFL': dict(xs=False, xeq='X*0.0000305176', zb=8, xu='-', xd=6),
           'KLPRDKVSOH': dict(xs=True, xeq='X*0.0468750000', zb=16, xu='%', xd=4),
           'KLPRDKVSOL': dict(xs=True, xeq='X*0.0468750000', zb=16, xu='%', xd=4)}
MNAMES = ('KFKWTMP', 'KFMDDSLAD', 'KFMDDSLFA')
FOCUS_MAP = (0x1D14BE, 0x1D14F2, 0x1D1526)
MAP_PAT = ('00040004' '00002ee05dc09f60' '00001e009600ff00', '00040004' '00001d4c3a98639c' '00000bb83a98639c')
SRC_XDF = 'ME9_C30_1X25T07_P010E500.xdf'          # proper-name map objects copied from here (proven in E)


def shape(f, a, n=16):
    return [i.mnemonic for i in md.disasm(f[a - 4 * n:a + 16], a - 4 * n)]


def curve_check(f, F, rec, frec):
    ev = []; ok = f[rec] == 4
    s = find_sites(f, rec); fs = find_sites(F, frec)
    if len(s) != 1 or len(fs) != 1: return False, 'sites %s / Focus %s' % ([hex(a) for a, v in s], [hex(a) for a, v in fs])
    site = s[0][0]
    ins = list(md.disasm(f[site:site + 24], site))
    blk = ' '.join('%s %s;' % (i.mnemonic, i.op_str) for i in ins[1:4])
    bl = next(i for i in ins if i.mnemonic == 'bl'); tgt = int(bl.op_str, 16)
    body = list(md.disasm(f[tgt:tgt + 360], tgt)); end = next(j for j, i in enumerate(body) if i.mnemonic == 'blr')
    xl = next(i.mnemonic for i in body if i.op_str.endswith('0(r4)'))
    vl = next(i.mnemonic for i in body[:end] if i.op_str.replace(' ', '') == 'r5,0(r4)')
    same = shape(f, site) == shape(F, fs[0][0])
    ok = ok and blk.startswith('lbz r3, 0(r31); addi r4, r31, 2; addi r5, r31, 0xa') and same
    return ok, dict(site=site, blk=blk, tgt=tgt, xl=xl, vl=vl, fsite=fs[0][0], same=same,
                    bytes_eq=f[rec:rec + 2 + 8 + 8] == F[frec:frec + 18] or f[rec + 2:rec + 10] == F[frec + 2:frec + 10])


def fresh_uid(xdf, n):
    x = open(os.path.join(xdfcheck.XDFDIR, xdf), encoding='latin-1').read()
    used = {int(u, 16) for u in re.findall(r'<XDF(?:TABLE|CONSTANT|FLAG|PATCH|FUNCTION)\s+uniqueid="(0x[0-9A-Fa-f]+)"', x)}
    u = max(used) + 1; out = []
    while len(out) < n:
        if u not in used: out.append(u)
        u += 1
    return ['0x%X' % v for v in out]


def sub_attr(seg, attr, val):
    return re.sub(r'%s="[^"]*"' % attr, '%s="%s"' % (attr, val), seg, count=1)


def edit_axis(b, aid, **kw):
    m = re.search(r'(<XDFAXIS id="%s".*?</XDFAXIS>)' % aid, b, re.S); seg = m.group(1); new = seg
    e = re.search(r'<EMBEDDEDDATA[^>]*/>', new).group(0); e2 = e
    for k in ('mmedtypeflags', 'mmedaddress', 'mmedelementsizebits'):
        if k in kw:
            e2 = sub_attr(e2, k, kw[k]) if k + '=' in e2 else e2.replace('<EMBEDDEDDATA ', '<EMBEDDEDDATA %s="%s" ' % (k, kw[k]))
    new = new.replace(e, e2)
    if 'eq' in kw: new = re.sub(r'<MATH equation="[^"]*"', '<MATH equation="%s"' % kw['eq'], new)
    if 'units' in kw: new = re.sub(r'<units>[^<]*</units>', '<units>%s</units>' % kw['units'], new, count=1)
    if 'dec' in kw: new = re.sub(r'<decimalpl>[^<]*</decimalpl>', '<decimalpl>%d</decimalpl>' % kw['dec'], new, count=1)
    return b.replace(seg, new)


def set_desc(b, d):
    if '<description>' in b: return re.sub(r'<description>.*?</description>', lambda m: '<description>%s</description>' % d, b, count=1, flags=re.S)
    return re.sub(r'(</title>(?:<CATEGORYMEM [^>]*/>)*)', lambda m: m.group(1) + '\n    <description>%s</description>' % d, b, count=1)


def verify(xdf, prog, xml, name, exp, work):
    root = ET.fromstring(xml); d = root.find('description').text
    assert d.startswith('[17 Dec 2026] ') and len(d) <= 1000, len(d)
    tmp = os.path.join(work, 'verify2_%s_%s.xdf' % (prog, name)); open(tmp, 'w', encoding='latin-1').write('<XDFFORMAT>\n' + xml + '</XDFFORMAT>\n')
    (n, t, k, info), = list(xdfcheck.xdf_objects(tmp)); assert n == name
    f = img(prog); res = []
    for p, (a, bits, sg, cnt) in exp.items():
        q = info[p]; assert (q['addr'], q['bits'], q['signed'], q['n']) == (a, bits, sg, cnt), (name, p, q)
        v = xdfcheck.values(f, q)
        if p in 'xy': assert all(y > x for x, y in zip(v, v[1:])), (name, p, v)
        res.append('%s=%s' % (p, ['%g' % x for x in v]))
    return '; '.join(res)


def main():
    work = sys.argv[1]; F = img('FOCUS'); rows = []; outs = []
    srcmaps = {n: b for n, b in tables(SRC_XDF) if n in MNAMES}
    for xdf, prog in IMG.items():
        f = img(prog); have = {}
        for n, b in tables(xdf):
            if n in CNAMES + MNAMES: have.setdefault(n, b)
        news = fresh_uid(xdf, 6); ni = 0
        # ---- curves: KLPRDKVS*
        for k, name in enumerate(CNAMES):
            xa = CURVE_X[prog][k]; rec = xa - 2; T = CURVE_T[name]
            ok, c = curve_check(f, F, rec, FOCUS_CURVE[k])
            if not ok: rows.append(dict(xdf=xdf, uniqueid=have.get(name) and head_parts(have[name])[0] or '', title=name, action='no_evidence', part='', new='', evidence=str(c))); continue
            fx = [struct.unpack_from('>H', f, xa + 2 * i)[0] for i in range(4)]
            fz = list(f[xa + 8:xa + 12]) if T['zb'] == 8 else list(struct.unpack_from('>4H', f, xa + 8))
            Fz = list(F[FOCUS_CURVE[k] + 10:FOCUS_CURVE[k] + 14]) if T['zb'] == 8 else list(struct.unpack_from('>4H', F, FOCUS_CURVE[k] + 10))
            Fx = list(struct.unpack_from('>4H', F, FOCUS_CURVE[k] + 2))
            ev = ('%s curve record 0x%X: count u8 %d; only site %X [%s] bl %X: breakpoints %s (%s), values %s; the 16-insn block before the site has the same shape as Focus RS site %X '
                  '(Focus A2L %s CURVE 0x%X): %s; x raw %s (Focus %s), values %s (Focus %s). 4x4 record at the old address is %s (see that row).' % (
                      prog, rec, f[rec], c['site'], c['blk'], c['tgt'], c['xl'], 'signed' if c['xl'] == 'lha' else 'unsigned', c['vl'], c['fsite'], name, FOCUS_CURVE[k],
                      c['same'], fx, Fx, fz, Fz, MNAMES[k]))
            assert (c['xl'] == 'lha') == T['xs'] and (c['vl'] == 'lbz') == (T['zb'] == 8)
            if name in have:
                b = have[name]; uid = head_parts(b)[0]
                old = re.findall(r'mmedaddress="(0x[0-9A-F]+)"', b)
                oe = re.findall(r'<MATH equation="([^"]*)"', b)
                nb = edit_axis(b, 'x', mmedtypeflags='0x1' if T['xs'] else '0x0', mmedaddress='0x%X' % xa, eq=T['xeq'], units=T['xu'], dec=T['xd'])
                nb = edit_axis(nb, 'z', mmedaddress='0x%X' % (xa + 8))
                od = head_parts(b)[4]
                d = cut(esc(DATE + 'Moved to the real KLPRDKVS curve (Focus RS curve code match, A2L CURVE): x 0x%X %s16 %s, values 0x%X u%d X (dez). Old: x %s %s, z %s %s, which is the 4x4 map %s (kept/added under that name). ' % (
                    xa, 's' if T['xs'] else 'u', T['xeq'], xa + 8, T['zb'], old[0], oe[0], old[-1], oe[-1], MNAMES[k])) + od, 1000)
                nb = set_desc(nb, d); action = 'replace_object'
                new = 'x=0x%X %s16 %s; z=0x%X u%d X' % (xa, 's' if T['xs'] else 'u', T['xeq'], xa + 8, T['zb'])
            else:                                                  # S27442 has no KLPRDKVSOL: new object from E500's
                b = {n: bb for n, bb in tables(SRC_XDF)}[name]; uid = news[ni]; ni += 1
                nb = re.sub(r'uniqueid="0x[0-9A-Fa-f]+"', 'uniqueid="%s"' % uid, b, count=1)
                nb = edit_axis(nb, 'x', mmedtypeflags='0x1' if T['xs'] else '0x0', mmedaddress='0x%X' % xa, eq=T['xeq'], units=T['xu'], dec=T['xd'])
                nb = edit_axis(nb, 'z', mmedaddress='0x%X' % (xa + 8))
                nb = set_desc(nb, esc(DATE + 'New: KLPRDKVSOL curve (missing in this XDF), placed by the Focus RS curve code match; x 0x%X s16 %s (oraim_w), values 0x%X u16 X (dez). Function BGDKVSPR.' % (xa, T['xeq'], xa + 8)))
                action = 'new_object'; new = 'x=0x%X s16 %s; z=0x%X u16 X' % (xa, T['xeq'], xa + 8)
            nb = nb.strip() + '\n'
            vr = verify(xdf, prog, nb, name, dict(x=(xa, 16, T['xs'], 4), z=(xa + 8, T['zb'], False, 4)), work)
            outs.append((xdf, uid, nb))
            rows.append(dict(xdf=xdf, uniqueid=uid, title=name, action=action, part='x,z', new=new, evidence=ev + ' | verified: ' + vr))
        # ---- 4x4 maps: proper names
        for k, name in enumerate(MNAMES):
            pat = bytes.fromhex(MAP_PAT[0 if k == 0 else 1])
            recs = [i for i in range(0x1C0000, len(f) - 64) if f.startswith(pat, i)]
            rec = recs[0] if k == 0 else recs[k - 1]
            frec = FOCUS_MAP[k]
            s = find_sites(f, rec); fs = find_sites(F, frec)
            same = len(s) == 1 and len(fs) == 1 and shape(f, s[0][0], 4) == shape(F, fs[0][0], 4)
            ev0 = ('%s 4x4 record 0x%X (u16 4,4) is Focus RS A2L %s MAP 0x%X (same breakpoints, same argument block shape at site %X vs Focus %X: %s; Focus r5/r4 = mifakh_w 0x803BD4, nmot_w; '
                   'routine + bench grid proven in E.csv: x-major, u16, unsigned axes). ' % (prog, rec, name, frec, s[0][0] if s else 0, fs[0][0] if fs else 0, same))
            if name in have:
                info = {n: i for n, t, kk, i in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, xdf)) if n == name}[name]
                good = info['x']['addr'] == rec + 4 and info['y']['addr'] == rec + 12 and info['z']['addr'] == rec + 20 and info['z']['bits'] == 16 and not info['x']['signed']
                rows.append(dict(xdf=xdf, uniqueid=head_parts(have[name])[0], title=name, action='no_change' if good else 'no_evidence', part='', new='',
                                 evidence=ev0 + 'existing object x 0x%X y 0x%X z 0x%X u16 (%s, %s, %s): %s' % (info['x']['addr'], info['y']['addr'], info['z']['addr'], info['x']['eq'], info['y']['eq'], info['z']['eq'], 'agrees' if good else 'DIFFERS')))
                continue
            b = srcmaps[name]; uid = news[ni]; ni += 1
            nb = re.sub(r'uniqueid="0x[0-9A-Fa-f]+"', 'uniqueid="%s"' % uid, b, count=1)
            for aid, a in (('x', rec + 4), ('y', rec + 12), ('z', rec + 20)): nb = edit_axis(nb, aid, mmedaddress='0x%X' % a)
            xi = {n: i for n, t, kk, i in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, SRC_XDF)) if n == name}[name]
            nb = set_desc(nb, esc(DATE + 'New: %s 4x4 map (Focus RS A2L MAP %s, values rel_uw_b100 %%); record 0x%X u16 nx=4 ny=4, x 0x%X, y 0x%X, 16*u16 values 0x%X column-major; read by the ECU lookup at site %X (code and bench proof in round6 E.csv). '
                                     'Previously this record was mislabelled %s in this XDF.' % (name, 'x ' + ('mifakh_w' if k == 1 else 'nmot_w') + ' y ' + ('nmot_w' if k == 1 else 'mifakh_w'), rec, rec + 4, rec + 12, rec + 20, s[0][0] if s else 0, CNAMES[k])))
            nb = nb.strip() + '\n'
            vr = verify(xdf, prog, nb, name, dict(x=(rec + 4, 16, False, 4), y=(rec + 12, 16, False, 4), z=(rec + 20, 16, False, 16)), work)
            outs.append((xdf, uid, nb))
            rows.append(dict(xdf=xdf, uniqueid=uid, title=name, action='new_object', part='x,y,z',
                             new='x=0x%X u16 %s; y=0x%X u16 %s; z=0x%X 4x4 u16 col-major %s' % (rec + 4, xi['x']['eq'], rec + 12, xi['y']['eq'], rec + 20, xi['z']['eq']),
                             evidence=ev0 + 'missing in this XDF | verified: ' + vr))
    for xdf, uid, xml in outs:
        open(os.path.join(OBJ, '%s__%s.xml' % (xdf, uid)), 'w', encoding='latin-1').write(xml)
    with open(os.path.join(OUT, 'E2.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, ['xdf', 'uniqueid', 'title', 'action', 'part', 'new', 'evidence']); w.writeheader(); w.writerows(rows)
    for r in rows: print(r['xdf'], r['uniqueid'], r['title'], r['action'], r['new'])


if __name__ == '__main__':
    main()
