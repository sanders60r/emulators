"""Round 6 F: decisions made by reading the code for the objects named in the brief (TOELDNWEMX,
NGDNSA, DRLDYNA, DMLLNGEZ) and for MKAUSGKRIT. Each check is re-run here (asserts) so that the
rows only come out when the code still shows what the evidence says.
    rows() -> list of F.csv rows; these override dupres.py rows for the same (xdf, uniqueid).
"""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codeid as C
import resolve as RS
import objs as OB
sys.path.insert(0, os.path.join(C.ME9, 'round5', 'A'))
import ctx as CTX

XP = {'P010E500': 'ME9_C30_1X25T07_P010E500.xdf', 'P010D600': 'ME9_P1_1X25T06_P010D600.xdf',
      'P010D500': 'ME9_P1_25T_S13190.xdf', 'P010E300': 'ME9_P1_25T_S17576.xdf', 'P010BB00': 'ME9_V50_S04318.xdf',
      'P010C900': 'ME9_P1_1X25T05_P010C900.xdf', 'P010CA10': 'ME9_P1_25T_S11857.xdf', 'P010G210': 'ME9_C30_S27442.xdf',
      'V70_S27438': 'ME9_V70_S27438.xdf'}
CTXP = {'V70_S27438': 'P020G200'}


def obj(tk, name):
    return [o for o in C.OBJS[tk] if o[1] == name]


def row(tk, o, action, ev, part='', old='', new=''):
    return dict(xdf=XP[tk], uniqueid=o[0], title=o[2], action=action, part=part, old=old, new=new, evidence=ev)


def toeldnwemx():
    out = []
    for tk in ('P010E500', 'P010D600', 'P010D500', 'P010E300'):
        T = C.IM[tk]
        inst = sorted(obj(tk, 'TOELDNWEMX'), key=lambda o: o[4]['z']['addr'])
        assert len(inst) == 2
        a0, a1 = inst[0][4]['z']['addr'], inst[1][4]['z']['addr']
        # first byte: lbz compared with tanslin (intake air temperature) in both camshaft blocks
        s0 = sorted(T.by[a0]); assert len(s0) == 2 and all(C.access(T, p) == 'lbz' for p in s0)
        tans = [CTX.dis(CTXP.get(tk, tk), p - 8, p - 4)[0] for p in s0]
        assert all('tanslin' in t for t in tans), tans
        # the oil-temperature limits of this BBDNWS variant: toelk_w < 16-bit limit, one per camshaft block
        lim = {}
        for p in range(s0[0] - 0x100, s0[1] + 0x10, 4):
            line = CTX.dis(tk, p, p + 4)[0]
            if 'toelk_w' in line:
                nxt = CTX.dis(tk, p + 4, p + 8)[0]
                if 'CAL' in nxt: lim[p] = int(nxt.split('CAL')[1].split()[0], 16)
        lims = ' / '.join('0x%X (lhz at %X)' % (a, p + 4) for p, a in sorted(lim.items()))
        first = sorted(lim.items())[0][1]
        names = {a: [o[1] for o in C.OBJS[tk] if any(v['addr'] == a for v in o[4].values())] for a in lim.values()}
        ev0 = ('not TOELDNWEMX: the code reads this byte with lbz at %s and compares it with tanslin '
               '(intake-air temperature, UBYTE temp_ub_q0p75_o48) in both camshaft blocks of BBDNWS '
               '(set bits 0x20 / 0x10 together with tmst limits); it is no oil temperature. The Focus RS '
               'BBDNWS (17D6A4) has no tans test, so no focus.a2l name exists for it; A (round 5) '
               'proved X*0.75-48 unsigned. In this BBDNWS variant the oil temperature has one 16-bit upper '
               'limit per camshaft (toelk_w < limit): %s, XDF names %s; the first block (bit 0x80, curve '
               'at the higher address like KLNDNWEMN in the Focus) is the inlet, so the TOELDNWEMX role is '
               '0x%X, titled %s in this XDF (not changed here).' % (
                   ','.join('%X' % p for p in s0), lims, names, first, '/'.join(names[first]) or '-'))
        out.append(row(tk, inst[0], 'flag_suspect', 'Suspect / do not use: ' + ev0))
        out.append(row(tk, inst[0], 'set_conversion', 'A (round 5): loaded unsigned (zext) and compared with TANSST/tanslin [UBYTE temp_ub_q0p75_o48]. ' + ev0,
                       part='z', old='signed=0;eq=X', new='signed=0;eq=X*0.75-48'))
    return out


def ngdnsa():
    out = []
    for tk in ('P010D600', 'P010D500'):
        T = C.IM[tk]; E = C.IM['P010E500']
        a, b = sorted(obj(tk, 'NGDNSA'), key=lambda o: o[4]['z']['addr'])
        l = obj(tk, 'NGDNSAL')[0]
        assert (a[4]['z']['addr'], b[4]['z']['addr'], l[4]['z']['addr']) == (0x1C5858, 0x1C5859, 0x1C585A)
        # the ramp blocks: lha of the gradient, li r3,0x28f; li r7,0x7f00; bl ramp (Focus AD890 NGDNSAL, AD8D0 NGDNSA)
        sA = T.by[0x1C585A]; sL = T.by[0x1C585C]
        assert len(sA) == 1 and C.access(T, sA[0]) == 'lha' and len(sL) == 1 and C.access(T, sL[0]) == 'lha' and sL[0] < sA[0]
        mA = C.ok_match(T, sA[0], E); mL = C.ok_match(T, sL[0], E)
        assert E.sites[mA[0]] == 0x1C5856 and E.sites[mL[0]] == 0x1C5858          # E500 XDF: NGDNSA / NGDNSAL
        fm = RS.fmap(tk); runA = fm[0][0x1C585A] if fm else 0
        common = ('D600-family layout is E500 +4 here. The code forming 0x1C585A (lha at %X) is matched (mutual, ctx %d/%d) to '
                  'the E500 code forming E500 NGDNSA 0x1C5856, also by E300 and G210 (dupres forward votes); 0x1C585C '
                  '(lha at %X, ctx %d/%d) to E500 NGDNSAL. Same structure as the Focus RS fuel cut-off ramps '
                  '(AD890: lha NGDNSAL 1C96EC first, AD8D0: lha NGDNSA 1C96EA second; lbz threshold, slwi 8, '
                  'li r3,0x28F, li r7,0x7F00, bl ramp). Read %d times by %X in the key-on + engine run. '
                  % (sA[0], mA[1], mA[2], sL[0], mL[1], mL[2], runA, sA[0]))
        out.append(row(tk, a, 'set_address', 'NGDNSA is the signed 16-bit word at 0x1C585A, not the byte 0x1C5858 '
                       '(0x1C5858 is a byte compared with vfzg at A35A8 = VSAA in E300/E500/G210). ' + common,
                       part='z', old='0x1C5858', new='0x1C585A'))
        out.append(row(tk, a, 'set_conversion', 'lha (signed 16-bit); focus.a2l NGDNSA SWORD nmotg_sw_q0p15625 = x*0.15625 '
                       '(as in every other ME9 XDF); factor not shown by code. ' + common, part='z',
                       old='bits=8;signed=1;eq=X', new='bits=16;signed=1;eq=X*0.15625'))
        out.append(row(tk, b, 'remove', 'stale second byte of a false byte split of NGDNSA: no code forms 0x1C5859 and the run '
                       'does not read it; the XDF already defines VWE there; NGDNSA itself is the word at 0x1C585A. ' + common))
        out.append(row(tk, l, 'set_address', 'NGDNSAL is the word at 0x1C585C (0x1C585A is NGDNSA). ' + common,
                       part='z', old='0x1C585A', new='0x1C585C'))
    return out


def drldyna():
    tk = 'P010BB00'; T = C.IM[tk]
    a, b = sorted(obj(tk, 'DRLDYNA'), key=lambda o: o[4]['z']['addr'])
    # the Focus / C900 DRLDYNA code (lha, signed compare with neg) has no counterpart in BB00
    best = 0
    C9 = C.IM['P010C900']
    for pa in C9.by[0x1C4AD6]:
        r = RS.best(C9, pa, T); best = max(best, r[1] if r else 0)
    F = C.IM['FOCUS']
    for pa in F.by[0x1C4ABA]:
        r = RS.best(F, pa, T); best = max(best, r[1] if r else 0)
    assert best < 7
    sb = sorted(T.by[b[4]['z']['addr']]); sa = sorted(T.by[a[4]['z']['addr']])
    common = ('P010BB00 has no DRLDYNA: the Focus RS (1C4ABA) and C900 (1C4AD6) DRLDYNA code (lha, signed, compared '
              'with a negated value) has no counterpart in this image (best masked context %d words; brute-force search '
              'of the C900 blocks AFF80-AFFC0 / 110328-110368: at most 5 of 16 words). ' % best)
    out = [row(tk, b, 'flag_suspect', 'Suspect / do not use: not DRLDYNA. ' + common +
               '0x1C309F is an unsigned byte limit: lbz at %s; the saturated 16-bit sum is clamped to it '
               '(clrlwi/cmpw, min) and stored to RAM 0x8041D8 / 0x8041D9; name unknown (code not matched to any '
               'reference).' % ','.join('%X' % p for p in sb)),
           row(tk, b, 'set_conversion', 'A (round 5): loaded 8-bit, zero-extended at A1138 / A1150 / 14D93C (unsigned). ' + common,
               part='z', old='signed=1;eq=X', new='signed=0;eq=X'),
           row(tk, a, 'flag_suspect', 'Suspect / do not use: not DRLDYNA. ' + common +
               '0x1C309E: lbz at %s, copied to RAM 0x8041D6; name unknown (not matched to any reference).' % ','.join('%X' % p for p in sa))]
    return out


def dmllngez():
    out = []
    for tk, call in (('P010BB00', '13A110->10F004'), ('V70_S27438', '1357F0->10EC88')):
        inst = sorted(obj(tk, 'DMLLNGEZ'), key=lambda o: o[4]['z']['addr'])
        k, v = inst
        ev = ('B (round 5) on the bench: call %s reads axis 0 (x) as s16 (synthetic axis s16 11/11 exact, u16 2/11) '
              'and axis 1 (y) as u8 (7/7 exact vs s8 1/7); focus.a2l KfAxUbAyUbSstxSwSstyUbWSw (x SWORD, y UBYTE) for '
              'DMLLNGEZ and DMLLNGEZV; the code selects either record and passes it to the same lookup call.' % call)
        for o, nm in ((k, 'DMLLNGEZ'), (v, 'DMLLNGEZV')):
            x, y = o[4]['x'], o[4]['y']
            assert x['bits'] == 16 and not x['signed'] and y['bits'] == 8 and y['signed']
            out.append(row(tk, o, 'set_conversion', ev + ' (%s)' % nm, part='x', old='signed=0;eq=%s' % x['eq'], new='signed=1;eq=%s' % x['eq']))
            out.append(row(tk, o, 'set_conversion', ev + ' (%s)' % nm, part='y', old='signed=1;eq=%s' % y['eq'], new='signed=0;eq=%s' % y['eq']))
    return out


def mkausgkrit():
    out = []
    F = C.IM['FOCUS']; fl = C.FBYNAME['LNXQTM']
    assert 'MKAUSGKRIT' not in C.FBYNAME and 'MKAUSGGDSM' not in C.FBYNAME
    for tk in ('P010BB00', 'P010C900', 'P010CA10', 'P010D500', 'P010D600', 'P010E300', 'P010E500', 'P010G210'):
        T = C.IM[tk]
        m = obj(tk, 'MKAUSGKRIT')[0]; ln = obj(tk, 'LNXQTM')[0]
        a = m[4]['z']['addr']
        if a != ln[4]['x']['addr'] - 2: continue
        n = struct.unpack('>H', T.f[a:a + 2])[0]
        npts = (ln[4]['z']['addr'] - ln[4]['x']['addr']) // 2
        mt = []
        for pt in sorted(T.by.get(a, [])):
            r = C.ok_match(T, pt, F)
            if r: mt.append('%X(%s)->Focus %X forms 0x%X = LNXQTM record (focus.a2l), ctx %d/%d' % (pt, C.access(T, pt), r[0], F.sites[r[0]], r[1], r[2]))
        fm = RS.fmap(tk); run = ('; run: read %d times by pc %X (lr %X)' % (fm[0][a], fm[1][a], fm[2][a])) if fm and fm[0][a] else ''
        assert n == npts and mt
        ev = ('0x%X is the record header of LNXQTM (UWORD number of axis points = %d; LNXQTM x axis at 0x%X, %d points), not '
              'MKAUSGKRIT: the code forms it only as the record pointer of the LNXQTM curve lookup: %s%s. '
              'The 17 Dec move matched by value (header %d x 0.000208333 is meaningless). focus.a2l has no MKAUSGKRIT / '
              'MKAUSGGDSM; the only code using an MKAUSGKRIT-like pair (V70 S27438 185780-185838: |lha 0x804108| > [1D3976], '
              'hysteresis call 1114A8 with r5=[1D3962], r6=[1D3978]) has no counterpart in this image (brute-force masked '
              'search: at most 9 of 26 words, no calibration reference), and the pre-17-Dec address was neither formed by '
              'code nor read in the run. MKAUSGKRIT is not shown to exist in this program; editing it here changes the '
              'LNXQTM point count.' % (a, n, ln[4]['x']['addr'], npts, '; '.join(mt), run, n))
        out.append(row(tk, m, 'flag_suspect', 'Suspect / do not use: ' + ev))
    return out


def rows():
    return toeldnwemx() + ngdnsa() + drldyna() + dmllngez() + mkausgkrit()


if __name__ == '__main__':
    for r in rows(): print(r['xdf'], r['uniqueid'], r['action'], r['part'], r['old'], r['new'], '|', r['evidence'][:250])
