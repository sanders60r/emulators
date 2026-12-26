"""Round 6 G: write out/round6/G.csv from the code matches (place.py / fmatch.py) and the decisions below.
Every set_address / keep row carries the accepted mutual matches that form the address; flag rows
carry what the code at the current address is in Focus RS (focus.a2l) and the unproven candidate.
    python write_g.py"""
import os, sys, csv, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G, place as P, xdfu

OUT = r'D:\Foundation\emulators\me9\out\round6\G.csv'
XDF_OF = {('V70_S27438' if not v.startswith('P0') else v): k for k, v in G.X.BINS.items()}

def fmt_parts(d): return ' '.join('%s=0x%X' % (k, d[k]) for k in sorted(d))

_fm = {}
def run(T, addrs):
    if T not in _fm: _fm[T] = G.RS.fmap(T) if T.startswith('P0') else None
    if not _fm[T]: return ''
    C, Pc, L = _fm[T]
    return 'run: ' + ', '.join(('%X read %d (pc %X lr %X)' % (a, C[a], Pc[a], L[a])) if C[a] else '%X not read' % a for a in sorted(set(addrs)))

def overlaps(T, new, own_uid):
    """Other objects of T's XDF whose parts cover a new address."""
    hits = set()
    for o in xdfu.objects(os.path.join(G.X.XDFDIR, XDF_OF[T])):
        if o['uid'] == own_uid: continue
        for k, p in o['parts'].items():
            n = int(p['rows'] or 1) * int(p['cols'] or 1); sz = n * p['bits'] // 8
            if any(p['addr'] <= a < p['addr'] + sz for a in new.values()): hits.add(o['name'])
    return sorted(hits)

def votes_ev(A, T):
    r = A[T]; L = []
    for k, d in sorted(r['votes'].items()):
        for a, ev in d.items(): L.append('%s=%X by %d site(s) [%s]: %s' % (k, a, len(ev), r['tier'].get(k), '; '.join(ev[:3])))
    return ' | '.join(L)

def rev_ev(A, T, only_other=True, O=None):
    L = []
    for a, pt, x in A[T]['rev']:
        if isinstance(x, tuple) and (not only_other or x[0].split('+')[0] != O):
            L.append('T %X forms %X = Focus %s (Focus %X ctx %d/%d)' % (pt, a, x[0], x[1], x[2], x[3]))
    return '; '.join(L[:4])

rows = []
def add(T, O, action, new, ev, uid=None, kind=None):
    for o in xdfu.objects(os.path.join(G.X.XDFDIR, XDF_OF[T])):
        if o['name'] != O or (uid and o['uid'] != uid) or (kind and o['kind'] != kind): continue
        old = {k: p['addr'] for k, p in o['parts'].items()}
        e = ev
        if action == 'set_address':
            ov = overlaps(T, new, o['uid'])
            e += ' | new place overlaps in this XDF: %s' % (', '.join(ov) if ov else 'none')
            r = run(T, new.values())
            if r: e += ' | ' + r
        rows.append(dict(xdf=XDF_OF[T], uniqueid=o['uid'], title=o['title'], action=action,
                         part=','.join(sorted(new or old)), old=fmt_parts(old), new=fmt_parts(new) if new else '', evidence=e))

def decided(A, T):
    return {k: list(d)[0] for k, d in A[T]['votes'].items() if len(d) == 1}

# ---------------- KFRAT
A = P.analyse('KFRAT')
for T in ('P010C900', 'P010CA10', 'V70_S27438'):
    add(T, 'KFRAT', 'keep', {}, 'Focus RS KFRAT call (1770F4: lis/addi r3 KFRAT after the FBZFRAT lookup, bl curve) matches: ' + votes_ev(A, T) +
        ('. The other candidate of round 5 (record +0x10D4) is KLTVTUMTA: its code matches Focus KLTVTUMTA sites CD680/D6D94 (ctx 103-127) and this XDF has KLTVTUMTA there; that is why both were read in the run, by different routines' if T != 'V70_S27438' else ''))
add('P010BB00', 'KFRAT', 'keep', {}, 'not code-proven by the C rule (Focus/C900/CA10/V70 KFRAT call matches BB00 17E960 with only 4 words: registers r30/r31 swapped), '
    'but 17E944..17E970 is the same call (lis/addi r3 FBZFRAT 1D1235, lbz r4, bl 8-bit lookup, slwi 8, lis/addi r3 1D1260, lhz r4, bl 0x10FD28, bl mul); KFRA/KORA sites of the same Focus routine match BB00 17E5DC/17E7FC (ctx 10/16); '
    'record bytes at 1D1260 equal the Focus KFRAT record exactly. Round 5 C row "move to x=1D22F6 z=1D2300" must NOT be applied: BB00 code forming 1D22F4 (CEC34, D8194) is Focus KLTVTUMTA (ctx 44/22, 159/21)')
for T in ('P010D500', 'P010D600', 'P010E300', 'P010E500', 'P010G210'):
    add(T, 'KFRAT', 'flag_suspect', {}, 'current record (x-2) is formed by code that Focus calls KLTVTUMTA: ' + rev_ev(A, T, O='KFRAT') +
        '; data there is a KLTVTUMTA-like curve (x 0..9000), not the KFRAT record. No proven KFRAT address: the Focus KFRAT call (1770F4) and the C900/CA10/V70 one match only 4 words '
        '(weak ' + ' '.join(A[T]['weak'][:2]) + '); no instruction sequence of the FBZFRAT->KFRAT call shape exists in this image (pattern.py), no site of the Focus FRA routine 176BC8 (KFRA, KORA, FRAMX, TMFRATUB ...) matches, '
        'and the KFRAT record bytes occur nowhere. KFRAT looks absent here (different FRA software); delete or hide the object rather than move it')

# ---------------- KFMRESKH / MRESKH
A = P.analyse('KFMRESKH'); AM = P.analyse('MRESKH')
for T in G.VOLVO:
    d = decided(A, T); ev = votes_ev(A, T)
    tbl = [o for o in xdfu.objects(os.path.join(G.X.XDFDIR, XDF_OF[T])) if o['name'] == 'KFMRESKH']
    for o in tbl:
        old = {k: p['addr'] for k, p in o['parts'].items()}
        if o['kind'] == 'XDFTABLE' and old == d:
            add(T, 'KFMRESKH', 'keep', {}, 'all parts formed by matched Focus code: ' + ev, uid=o['uid'])
        else:
            mr = [x for x in AM[T]['votes'].get('z', {}).items()]
            mev = '; '.join('%X by %s' % (a, '; '.join(e[:3])) for a, e in mr if a == old.get('z'))
            add(T, 'KFMRESKH', 'flag_suspect', d, 'this object (16-bit scalar) sits on MRESKH, not KFMRESKH: Focus MRESKH code (exact address 1D5826) forms it: ' + mev +
                '; MRESKH value %s vs Focus MRESKH %s (same equation). The object is MRESKH mislabelled (rename to MRESKH; address and scalar layout are right for MRESKH). '
                'KFMRESKH itself is a 6x4 8-bit map with external axes, proven at %s (cnt bytes 06/04 before x/y, x %s monotonic, y %s): %s. Needs a new map object, not an address move of this scalar' %
                (G.fmtl(G.vals(T, G.objs('FOCUS')['MRESKH']['z'], old['z'])), G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')['MRESKH']['z'])), fmt_parts(d),
                 G.fmtl(G.vals(T, G.objs('FOCUS')['KFMRESKH']['x'], d['x'])), G.fmtl(G.vals(T, G.objs('FOCUS')['KFMRESKH']['y'], d['y'])), ev), uid=o['uid'])
for T in ('P010E300', 'P010G210'):
    add(T, 'MRESKH', 'keep', {}, 'Focus MRESKH code forms it: ' + votes_ev(AM, T).split(' | ')[0])

# ---------------- KLFZWMNST (E300)
A = P.analyse('KLFZWMNST', ['P010E300'])
add('P010E300', 'KLFZWMNST', 'set_address', decided(A, 'P010E300'), 'Focus KLFZWMNST code (routine 17922C) matches: ' + votes_ev(A, 'P010E300') +
    ' | current place is KFTHMDMMS: ' + rev_ev(A, 'P010E300', O='KLFZWMNST') + ' (bytes at 1CB6CB equal Focus KFTHMDMMS 1D3FC1) | new record bytes 1D3416.. equal the Focus KLFZWMNST record exactly (x [-39.75 -20.25 0 20.25 45 90] monotonic, z raw 051F 051F 0820 0820 051F 0148)')

# ---------------- S6M0184
A = P.analyse('S6M0184')
for T in ('P010C900', 'P010CA10', 'V70_S27438'):
    add(T, 'S6M0184', 'keep', {}, 'Focus S6M0184 code matches: ' + votes_ev(A, T))
d = decided(A, 'P010BB00')
add('P010BB00', 'S6M0184', 'set_address', d, 'Focus S6M0184 code (C6B38, lbz 1D0B0D) matches: ' + votes_ev(A, 'P010BB00') + ' | current place: ' + rev_ev(A, 'P010BB00', O='S6M0184') +
    ' | new bytes 01 84 85 (OBDMID 01, TID 84) equal Focus S6M0184; old 01 28 2D does not')
cand = {'P010D500': '1D0C77 (no code forms it directly; pointer table at 1C5E5C lists 5D0C74/5D0C77/5D0C7A... = S6M0183/S6M0184/..., bytes 01 84 85 equal Focus)',
        'P010D600': '1D0C77 (no direct code; pointer table 1C5E5C -> 5D0C77, bytes 01 84 85 equal Focus)',
        'P010E300': '1D0E7F (formed by C6900 [C64EC+414], same shape as Focus C6B38 but match only 5 words because S6D* is read with lhz here, lbz in Focus; bytes 01 84 85)',
        'P010E500': '1D0ECF (C5A88, E300 C6900 matches it ctx 193/0; Focus only 5 words; bytes 01 84 85)',
        'P010G210': '1D0825 (CA200, E300 C6900 matches it ctx 118/0; Focus only 5 words; bytes 01 84 85)'}
for T, c in cand.items():
    add(T, 'S6M0184', 'flag_suspect', {}, 'current place is not S6M0184: ' + rev_ev(A, T, O='S6M0184') + ' (bytes there are not 01 84 xx). Unproven candidate (not code-matched by the C rule): ' + c)

# ---------------- KATBFXM
A = P.analyse('KATBFXM')
for T in ('P010BB00', 'V70_S27438'):
    add(T, 'KATBFXM', 'keep', {}, 'Focus KATBFXM code matches: ' + votes_ev(A, T))
for T in ('P010C900', 'P010CA10', 'P010D500', 'P010D600'):
    d = decided(A, T)
    add(T, 'KATBFXM', 'set_address', d, 'Focus KATBFXM lookup (13ECA8.. lis/addi r31 KATBFXM, addi r4 +2, addi r5 +12, bl curve) matches: ' + votes_ev(A, T) +
        ' | current record (x-2) is ZKARIH1: ' + rev_ev(A, T, O='KATBFXM') + '; its bytes equal Focus ZKARIH1 (1D1282) exactly | new: 5-point record, x %s monotonic (Focus %s), z %s (Focus %s)' %
        (G.fmtl(G.vals(T, G.objs(T)['KATBFXM']['x'], d['x'])), G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')['KATBFXM']['x'])),
         G.fmtl(G.vals(T, G.objs(T)['KATBFXM']['z'], d['z'])), G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')['KATBFXM']['z']))))
for T in ('P010E300', 'P010E500', 'P010G210'):
    add(T, 'KATBFXM', 'flag_suspect', {}, 'current record (x-2) is ZKARIH1 per Focus code: ' + rev_ev(A, T, O='KATBFXM') + '; its bytes equal Focus ZKARIH1. No proven KATBFXM: Focus routine 13E9C8 matches only 7-8 words (' + ' '.join(A[T]['weak'][:2]) + '), donors (BB00/C900/CA10/D500/D600/V70) likewise; '
        'no record with the KATBFXM axis bytes found')

# ---------------- DRLSOLA
A = P.analyse('DRLSOLA')
for T in ('P010E500', 'V70_S27438'):
    add(T, 'DRLSOLA', 'keep', {}, 'Focus DRLSOLA code matches: ' + votes_ev(A, T))
for T in ('P010C900', 'P010CA10', 'P010D500', 'P010D600', 'P010E300'):
    d = decided(A, T)
    add(T, 'DRLSOLA', 'set_address', {'z': d['z']}, 'z: Focus DRLSOLA site 1268F4 (exact 1C6514) matches: ' + votes_ev(A, T) + ' (x is proven where it is) | current z = AHEKABB+2: ' + rev_ev(A, T, O='DRLSOLA') +
        ' | new z values %s = Focus %s; old z %s; z-x distance becomes 0x%X = Focus 0x6B' % (G.fmtl(G.vals(T, G.objs(T)['DRLSOLA']['z'], d['z'])), G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')['DRLSOLA']['z'])),
                                                                                         G.fmtl(G.vals(T, G.objs(T)['DRLSOLA']['z'], G.objs(T)['DRLSOLA']['z']['addr'])), G.objs(T)['DRLSOLA']['x']['addr'] - d['z']))
add('P010BB00', 'DRLSOLA', 'flag_suspect', {'z': 0x1C4AB4}, 'x proven where it is (' + votes_ev(A, 'P010BB00') + '). z: current 1C4A90 = AHEKABB+2 (' + rev_ev(A, 'P010BB00', O='DRLSOLA') +
    '). DRLSOLA\'s own site (Focus 1268F4) has no accepted match in BB00 (3/1, nor from donors), so z=1C4AB4 is a layout inference: FASKIV1/MILANTI/TMASKIV1 (Focus 1C6510-12, DRLSOLA at +4) are formed at 1C4AB0-2 by Focus-matched code (ctx 193), '
    'x-z = 0x%X (Focus 0x6B), values at 1C4AB4 = Focus [768 x8]' % (0x1C4B1B - 0x1C4AB4))

# ---------------- neighbours found by the overlap check of the moves above
A = P.analyse('KLMISALULL', ['P010E300', 'P010BB00'])
d = decided(A, 'P010E300')
add('P010E300', 'KLMISALULL', 'set_address', {'z': d['z']}, 'found because the DRLSOLA move overlaps it. z: Focus KLMISALULL site 1269D0 (exact 1C6534) matches: ' + votes_ev(A, 'P010E300') +
    ' (x proven where it is) | current z 1C8AD8 = FASKIV1 (E300 11B5D0 forms it = Focus 110C08 FASKIV1 ctx 193/0) | new z %s vs Focus %s; old %s' %
    (G.fmtl(G.vals('P010E300', G.objs('P010E300')['KLMISALULL']['z'], d['z'])), G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')['KLMISALULL']['z'])),
     G.fmtl(G.vals('P010E300', G.objs('P010E300')['KLMISALULL']['z'], 0x1C8AD8))))
add('P010BB00', 'KLMISALULL', 'flag_suspect', {'z': 0x1C4AD4}, 'found next to DRLSOLA. x proven where it is (' + votes_ev(A, 'P010BB00') + '). z 1C4AB0 is FASKIV1 (formed by BB00 code matching Focus FASKIV1 110C08, ctx 193) and its bytes are not a KLMISALULL curve. '
    'Focus site 1269D0 has no accepted match in BB00 (same as DRLSOLA), so z=1C4AD4 (= DRLSOLA candidate 1C4AB4 + 0x20 as in Focus; values [1.953 .. 9.375] like Focus [0.78 .. 9.375]) is a layout inference only')
AS = P.analyse('KATBFXM', ['P010D500', 'P010D600'])
for T in ('P010D500', 'P010D600'):
    add(T, 'S6M2180', 'flag_suspect', {}, 'found because the KATBFXM move overlaps it: this XDF puts S6M2180 on the KATBFXM record header (count word), which Focus KATBFXM code forms: ' +
        votes_ev(AS, T).split(' | ')[0] + '. No code forms it as S6M2180 (Focus S6M2180 1D181E has no reference site); address unknown')

# ---------------- CWKONLS
A = P.analyse('CWKONLS', ['P010D500'])
add('P010D500', 'CWKONLS', 'set_address', decided(A, 'P010D500'), 'Focus CWKONLS code (F377C+15C..+1C4, 7 sites) matches: ' + votes_ev(A, 'P010D500') +
    ' | current 1D4078 is formed by A6E24/161B68, which match C900 A6794 / CA10 / V70 A7334 (ctx 193/0) where those XDFs have CWLREBMD (not in focus.a2l) | value 03 at both; Focus CWKONLS 03')

# ---------------- KLPRDKVS* (E300, address only)
for O in ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL'):
    A = P.analyse(O, ['P010E300']); d = decided(A, 'P010E300')
    add('P010E300', O, 'set_address', d, 'address only (layout handled elsewhere). Focus %s code (routine 175108) matches: ' % O + votes_ev(A, 'P010E300') +
        ' | no code forms the current parts as %s (%s) | new x %s monotonic = Focus %s' % (O, rev_ev(A, 'P010E300', only_other=False) or 'no site matches', G.fmtl(G.vals('P010E300', G.objs('FOCUS')[O]['x'], d['x'])),
                                                                          G.fmtl(G.X.values(G.imgs()['FOCUS'].f, G.objs('FOCUS')[O]['x']))))

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=['xdf', 'uniqueid', 'title', 'action', 'part', 'old', 'new', 'evidence'], lineterminator='\n')
    w.writeheader(); w.writerows(rows)
print(collections.Counter(r['action'] for r in rows), len(rows))
for r in rows: print(r['xdf'][:24], r['uniqueid'], r['title'].split(' - ')[0], r['action'], r['old'], '->', r['new'])
