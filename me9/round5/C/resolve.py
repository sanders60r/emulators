"""Round 5 C: settle the open ME9 definition conflicts by which address the ECU code reads.

Input: me9/out/conflicts_settled_2026-12-17.csv, rows with verdict 'open'.
For each conflicting part (x / y / z) of an object in target program T:
  1. Reference programs R: the Focus RS image (Focus RS XDF, checked against focus.a2l) and every
     other Volvo image (8 P1 programs + V70 S27438) whose XDF has the object at an address that was
     never in conflict (not in ME9_definitions_conflicts_2026-12-15.csv).
  2. Code sites in R that form R's address of the part (refs.static_refs: r2-relative D-form,
     lis+D-form, lis/addi pointers; exact address only, no record offsets).
  3. Each R site is matched to T: the T site (an instruction of T that forms a calibration
     address) whose masked code context is the longest contiguous run equal to R's around the
     site. Mask: branch targets, load/store displacements, addi/lis immediates; ori/andi/cmpi/rlwinm
     constants are kept (they tell repeated codeword-bit blocks apart). Accepted when the context
     is >= MINCTX words, strictly longer than any other T site's (margin >= MARGIN), and mutual
     (the best R site for that T site is the same R site).
  4. The address that matched T site forms is the vote.
  Proven (per part) when accepted matches vote for exactly one of the two candidates and none for
  the other; 'other_address' when all accepted votes agree on a third address.
Run-time evidence: the fmap of T (key-on + engine run; %TEMP%/me9probe/fmap_<prog>.pkl) gives the
last PC / LR reading each byte; reported, and a candidate read from a matched site confirms it.

    python resolve.py [--csv OUT.csv] [--md OUT.md] [--only OBJ]
"""
import os, sys, csv, struct, pickle, array, collections, argparse, bisect

ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9); sys.path.insert(0, os.path.join(ME9, 'xdfcheck'))
import xdfcheck as X, enginerun, refs

SRC = os.path.join(ME9, 'out', 'conflicts_settled_2026-12-17.csv')
ORIG = r'D:\Foundation\ME9_Logging_Library\ME9_definitions_conflicts_2026-12-15.csv'
GH = r'D:\Foundation\ME9_Disasm\out'
CACHE = os.path.join(os.environ.get('TEMP', '.'), 'round5C_cache.pkl')
MINCTX, MARGIN = 10, 3
MAXEXT = 96

FOCUS = 'FOCUS'


def r2_of(f):
    """Run-time r2: the last lis r2 / addi|ori r2 pair in the code (the init after the boot copy)."""
    W = struct.unpack('>%dI' % (0x1C0000 // 4), f[:0x1C0000]); v = None
    for i in range(len(W) - 3):
        if W[i] >> 16 == 0x3C40:
            for j in range(i + 1, i + 4):
                if W[j] >> 16 in (0x3842, 0x6042):
                    lo = W[j] & 0xFFFF
                    if W[j] >> 16 == 0x3842 and lo & 0x8000: lo -= 0x10000
                    v = (((W[i] & 0xFFFF) << 16) + lo) & 0xFFFFFFFF
    return v


def mask(v):
    op = v >> 26
    if op == 18: return v & 0xFC000003
    if op == 16: return v & 0xFFFF0003
    if op == 14: return v if (v >> 16) & 31 == 0 else v & 0xFFFF0000      # keep li constants
    if op == 15: return v & 0xFFFF0000
    if 32 <= op <= 55 or op in (56, 57, 58, 62): return v & 0xFFFF0000
    return v


class Img:
    def __init__(s, key, path, xdf):
        s.key, s.path, s.xdf = key, path, xdf
        f = open(path, 'rb').read(); s.f = f
        s.r2 = r2_of(f)
        n = 0x1C0000 // 4
        s.M = [mask(w) for w in struct.unpack('>%dI' % n, f[:n * 4])]
        sites = {}
        refs.static_refs(f, s.r2, sites=sites)
        s.sites = sites                                   # pc -> calibration address
        s.by = collections.defaultdict(list)
        for pc, a in sites.items(): s.by[a].append(pc)
        s.idx = {}
        for w in (2, 1):
            d = collections.defaultdict(list)
            for pc in sites:
                i = pc // 4
                if i - w < 0 or i + w >= n: continue
                d[tuple(s.M[i - w:i + w + 1])].append(pc)
            s.idx[w] = dict(d)


def ctx(A, pa, B, pb):
    """Contiguous equal masked words around A@pa and B@pb (site itself included)."""
    i, j = pa // 4, pb // 4
    if A.M[i] != B.M[j]: return 0
    n = 1; k = 1
    while k <= MAXEXT and i - k >= 0 and j - k >= 0 and A.M[i - k] == B.M[j - k]: n += 1; k += 1
    k = 1
    while k <= MAXEXT and i + k < len(A.M) and j + k < len(B.M) and A.M[i + k] == B.M[j + k]: n += 1; k += 1
    return n


def best(A, pa, B):
    """Best B site for A's site pa: (pc, score, second score)."""
    i = pa // 4; cands = None
    if 0 not in B.idx:
        d = collections.defaultdict(list)
        for pc in B.sites: d[(B.M[pc // 4],)].append(pc)
        B.idx[0] = dict(d)
    for w in (2, 1, 0):
        k = tuple(A.M[i - w:i + w + 1])
        c = B.idx[w].get(k)
        if c: cands = c; break
    if not cands: return None
    sc = sorted(((ctx(A, pa, B, pb), pb) for pb in cands[:20000]), reverse=True)
    top, pb = sc[0]; sec = sc[1][0] if len(sc) > 1 else 0
    return pb, top, sec


def load_all():
    if os.path.exists(CACHE):
        return pickle.load(open(CACHE, 'rb'))
    P = dict(enginerun.programs())
    imgs = {}
    for xdf, b in X.BINS.items():
        key = b if b in P else 'V70_S27438'
        imgs[key] = Img(key, P.get(b, b), xdf)
        print('loaded', key, hex(imgs[key].r2), len(imgs[key].sites), 'sites', flush=True)
    imgs[FOCUS] = Img(FOCUS, X.FOCUS_BIN, os.path.basename(X.FOCUS_XDF))
    print('loaded FOCUS', hex(imgs[FOCUS].r2), len(imgs[FOCUS].sites), flush=True)
    pickle.dump(imgs, open(CACHE, 'wb'))
    return imgs


def funcs(prog):
    p = os.path.join(GH, prog, 'ghidra', 'g_funcs.tsv')
    if not os.path.exists(p): return None
    L = []
    for line in open(p):
        t = line.split('\t')
        try: L.append((int(t[0], 16), int(t[2])))
        except (ValueError, IndexError): pass
    L.sort(); return L


def entry(im, pc, back=4096):
    """Routine entry: the nearest stwu r1,-n(r1) at or before pc (ME9 prologue)."""
    f = im.f
    for k in range(0, back):
        p = pc - 4 * k
        if p < 0: break
        if f[p] == 0x94 and f[p + 1] == 0x21 and f[p + 2] & 0x80: return p
    return None


def fmap(prog):
    p = os.path.join(os.environ['TEMP'], 'me9probe', 'fmap_%s.pkl' % prog)
    if not os.path.exists(p): return None
    C, Pc, L = pickle.load(open(p, 'rb'))
    return array.array('I', C), array.array('I', Pc), array.array('I', L)


def parse_spec(s):
    return {k: int(v, 16) for k, v in (t.split('=') for t in s.split())}


A2L_FOCUS = r'D:\Foundation\ECU_File_Archive\A2L Files\ME9\_Software not named\focus.a2l'


def focus_a2l():
    """{address: [names]} of focus.a2l CHARACTERISTIC / AXIS_PTS (descriptions may hold "" quotes)."""
    import re
    t = open(A2L_FOCUS, encoding='latin-1').read(); out = collections.defaultdict(list); byname = {}
    for kind in ('CHARACTERISTIC', 'AXIS_PTS'):
        for m in re.finditer(r'/begin %s\s+(\S+)\s+"(?:[^"]|"")*"\s+(?:(\w+)\s+)?(0x[0-9A-Fa-f]+)' % kind, t):
            ad = int(m.group(3), 16) & 0x1FFFFF; out[ad].append(m.group(1)); byname[m.group(1)] = ad
    return out, byname


def accept(top, sec, A=None, pa=None, B=None, pb=None):
    """Long unique context; or a shorter one (>= 7 words, no rival) at the same offset in the routine."""
    if top >= MINCTX and top - sec >= MARGIN: return True
    if top >= 7 and sec == 0 and A is not None:
        ea, eb = entry(A, pa), entry(B, pb)
        return ea is not None and eb is not None and pa - ea == pb - eb
    return False


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--csv'); ap.add_argument('--only')
    a = ap.parse_args()
    imgs = load_all()
    objs = {k: {n: info for n, t, kd, info in X.xdf_objects(os.path.join(X.XDFDIR, im.xdf))} for k, im in imgs.items()}
    orig = {(r['definition'], r['object']) for r in csv.DictReader(open(ORIG, encoding='utf-8-sig'))}
    allrows = list(csv.DictReader(open(SRC, encoding='utf-8')))
    still_open = {(r['definition'], r['object']) for r in allrows if r['verdict'] == 'open'}
    rows = [r for r in allrows if r['verdict'] == 'open']
    if a.only: rows = [r for r in rows if r['object'] in a.only.split(',')]
    fa2l, fbyname = focus_a2l()
    # names at each address, per reference image (XDF parts; Focus: A2L too). Pairs still open are no names.
    names = {}
    for k, ob in objs.items():
        d = collections.defaultdict(set)
        for n, o in ob.items():
            if k != FOCUS and (imgs[k].xdf.replace('.xdf', ''), n) in still_open: continue
            for p, v in o.items(): d[v['addr']].add(n)
        if k == FOCUS:
            for ad, ns in fa2l.items(): d[ad].update(ns)
        else:
            for ad in [ad for ad, ns in d.items() if len(ns) > 1]: del d[ad]   # two objects on one place: XDF broken there
        names[k] = d
    # places still disputed in each Volvo program (all parts of its open conflicts): its XDF is not
    # trusted within 32 bytes of them, neither as a donor nor to name an address
    def_key = {im.xdf.replace('.xdf', ''): k for k, im in imgs.items()}
    disputed = collections.defaultdict(list)
    for r0 in allrows:
        if r0['verdict'] == 'open':
            disputed[def_key[r0['definition']]] += list(parse_spec(r0['current']).values())
    def near_disputed(rk, ad):
        return rk != FOCUS and any(abs(ad - d) <= 32 for d in disputed.get(rk, ()))
    starts = {}
    for k, ob in objs.items():
        d = collections.defaultdict(set)
        for n, o in ob.items():
            for v in o.values(): d[v['addr']].add(n)
        starts[k] = d
    FM = {}
    out = []
    for r in rows:
        T = imgs[r['program']]; tk = r['program']; O = r['object']
        if tk not in FM: FM[tk] = fmap(tk)
        cur, cm = parse_spec(r['current']), parse_spec(r['code-matched'])
        tob = objs[tk].get(O, {})
        xcur = {p: v['addr'] for p, v in tob.items()}
        stale = any(xcur.get(p) != v for p, v in cur.items())
        parts = [p for p in cm if cur.get(p) != cm[p]]
        pres = {}; evs = []
        for part in parts:
            c, m = cur.get(part), cm[part]
            votes = collections.defaultdict(list)       # T address -> [(ref, R pc, T pc, ctx, second, offset)]
            weak = []; nref = []
            for rk, R in imgs.items():
                if rk == tk: continue
                tier = 'F' if rk == FOCUS else ('V' if (R.xdf.replace('.xdf', ''), O) not in orig else
                                                 ('S' if (R.xdf.replace('.xdf', ''), O) not in still_open else None))
                if tier is None: continue
                rob = objs[rk].get(O, {})
                ro = rob.get(part)
                if not ro: continue
                tp = tob.get(part)
                if tp and (ro['bits'] != tp['bits'] or ro['n'] != tp['n']): continue
                ra = ro['addr']
                if near_disputed(rk, ra): continue
                if rk != FOCUS and len({n for n, o2 in objs[rk].items() for v in o2.values() if v['addr'] == ra}) > 1:
                    continue                              # another object on the same place in that XDF
                if rk == FOCUS and O in fbyname and not any(fbyname[O] <= v['addr'] <= fbyname[O] + 8 for v in rob.values()):
                    continue                              # Focus XDF not at its A2L place: no reference
                heads = [(ra, 0)] if ra in R.by else []
                if not heads:
                    lo = min(v['addr'] for v in rob.values())
                    cands = {v['addr'] for p2, v in rob.items() if p2 != part and v['addr'] < ra}
                    if len(rob) > 1: cands |= {lo - d for d in range(1, 5)}       # record header of a table, not for scalars
                    for h in sorted(cands, reverse=True):
                        if h in R.by and (h not in starts[rk] or O in starts[rk][h]):
                            heads.append((h, ra - h)); break
                if not heads: continue
                nref.append(rk.replace('P010', '') + ('*' if tier == 'S' else '') + ('' if heads[0][1] == 0 else '(rec+%d)' % heads[0][1]))
                for h, off in heads:
                    for pa in R.by[h]:
                        b = best(R, pa, T)
                        if not b: continue
                        pb, top, sec = b
                        ta = T.sites[pb] + off
                        ok = accept(top, sec, R, pa, T, pb)
                        if ok:
                            bb = best(T, pb, R)
                            ok = bb is not None and bb[0] == pa
                        rec = (rk, pa, pb, top, sec, off, tier)
                        if ok: votes[ta].append(rec)
                        else: weak.append((ta, rec))
            # reverse identification: what the T code forming each candidate forms in the references
            ident = {}
            for nm, X_ in (('cur', c), ('cm', m)):
                found = collections.defaultdict(set)
                for pt in T.by.get(X_, []):
                    for rk, R in imgs.items():
                        if rk == tk: continue
                        # a program whose own place of this object is still disputed does not name
                        if rk != FOCUS and (R.xdf.replace('.xdf', ''), O) in still_open: continue
                        b = best(T, pt, R)
                        if not b: continue
                        pr, top, sec = b
                        if not accept(top, sec, T, pt, R, pr): continue
                        bb = best(R, pr, T)
                        if bb is None or bb[0] != pt: continue
                        if near_disputed(rk, R.sites[pr]): continue
                        for n in names[rk].get(R.sites[pr], ()): found[n].add(rk.replace('P010', ''))
                ident[nm] = found
            def is_O(f): return O in f
            def other(f): return {n: v for n, v in f.items() if n != O}
            fv = {k: v for k, v in ((k, [x for x in v if x[6] == 'F']) for k, v in votes.items()) if v}
            vv = {k: v for k, v in ((k, [x for x in v if x[6] == 'V']) for k, v in votes.items()) if v}
            sv = {k: v for k, v in ((k, [x for x in v if x[6] == 'S']) for k, v in votes.items()) if v}
            basis = ''; dec = None
            for lab, vs in (('Focus RS (A2L-backed)', fv), ('Volvo donors never in conflict', vv), ('Volvo donors settled 17 Dec', sv)):
                if len(vs) == 1:
                    dec = list(vs)[0]
                    progs = sorted({x[0].replace('P010', '') for x in vs[dec]})
                    basis = '%s: %s' % (lab, ','.join(progs))
                    dis = {k: v for k, v in votes.items() if k != dec}
                    if dis: basis += '; disagreeing: ' + ', '.join('%X by %s' % (k, ','.join(sorted({x[0].replace('P010', '') for x in v}))) for k, v in dis.items())
                    break
                if len(vs) > 1:
                    cnt = sorted(((len({x[0] for x in v}), k) for k, v in vs.items()), reverse=True)
                    if lab != 'Focus RS (A2L-backed)' and cnt[0][0] >= 3 and cnt[0][0] >= 3 * cnt[1][0]:
                        dec = cnt[0][1]
                        basis = '%s, majority: %s' % (lab, ', '.join('%X by %s' % (k, ','.join(sorted({x[0].replace('P010', '') for x in vs[k]}))) for n, k in cnt))
                    break
            # reverse identification can settle it when forward votes do not
            if dec is None:
                ic, im_ = ident['cur'], ident['cm']
                if is_O(ic) and not is_O(im_) and other(im_): dec = c; basis = 'reverse: cur code is %s in %s; cm code is %s' % (O, ','.join(sorted(ic[O])), '/'.join('%s(%s)' % (n, ','.join(sorted(v))) for n, v in other(im_).items()))
                elif is_O(im_) and not is_O(ic) and other(ic): dec = m; basis = 'reverse: cm code is %s in %s; cur code is %s' % (O, ','.join(sorted(im_[O])), '/'.join('%s(%s)' % (n, ','.join(sorted(v))) for n, v in other(ic).items()))
                else:
                    def strong_other(f):
                        ps = {p for v in other(f).values() for p in v}
                        return not is_O(f) and ('FOCUS' in ps or len(ps) >= 2)
                    def nm_(f): return '/'.join('%s(%s)' % (n, ','.join(sorted(v))) for n, v in other(f).items())
                    if strong_other(ic) and strong_other(im_):
                        basis = 'neither candidate: cur code is %s; cm code is %s' % (nm_(ic), nm_(im_))
                    elif strong_other(im_) and not ic:
                        dec = c; basis = 'by refutation: cm code is %s; cur has no matched code' % nm_(im_)
                    elif strong_other(ic) and not im_:
                        dec = m; basis = 'by refutation: cur code is %s; cm has no matched code' % nm_(ic)
            elif dec in (c, m):
                # contradiction check: the decided address formed by code that is another object in Focus
                od = ident['cur' if dec == c else 'cm']
                if 'FOCUS' in {p for v in other(od).values() for p in v} and not is_O(od):
                    basis += '; NOTE reverse names it %s' % '/'.join(other(od))
            if dec is not None and not basis.startswith('Focus'):
                # the Focus RS code at the decided address is another object: the Volvo donors are overruled
                fdec = set()
                for pt in T.by.get(dec, []):
                    bF = best(T, pt, imgs[FOCUS])
                    if bF and accept(bF[1], bF[2], T, pt, imgs[FOCUS], bF[0]) and (best(imgs[FOCUS], bF[0], T) or [None])[0] == pt:
                        fdec |= names[FOCUS].get(imgs[FOCUS].sites[bF[0]], set())
                if fdec and O not in fdec:
                    basis = 'contradicted: Focus RS code at %X is %s; was %s' % (dec, '/'.join(sorted(fdec)), basis); dec = None
            if dec is not None and c is None and dec in cur.values():
                dec = c = None; res = 'keep_current'
                basis += '; this part is the address of another part (axis = data in the reference XDF): nothing to change'
            elif dec is None: res = 'no_evidence' if not votes else 'split'
            elif dec == c: res = 'keep_current'
            elif dec == m: res = 'move'
            else:
                strong = fv.get(dec) or len({x[0] for x in votes[dec]}) >= 2
                res = ('other:%X' % dec) if strong else 'no_evidence'
                if not strong: basis = 'lean (one Volvo donor only) to third address %X; ' % dec + basis
            if res == 'split':
                lean = sorted(((len({x[0] for x in v}), k) for k, v in votes.items()), reverse=True)
                basis = ((basis + '; ') if basis.startswith('contradicted') else '') + 'donors: ' + ', '.join('%X by %d prog' % (k, n) for n, k in lean)
            runok = ''; run = []
            if FM[tk]:
                C, Pc, L = FM[tk]
                for nm, ad in (('cur', c), ('cm', m)):
                    if ad is None: run.append('cur has no %s' % part); continue
                    if C[ad]: run.append('%s %X read %d by pc %X lr %X' % (nm, ad, C[ad], Pc[ad], L[ad]))
                    else: run.append('%s %X not read' % (nm, ad))
                if dec is not None and C[dec]:
                    tps = [x[2] for x in votes.get(dec, [])] + list(T.by.get(dec, []) if basis.startswith('reverse') else [])
                    if any(Pc[dec] == p or 0 <= L[dec] - p <= 0x60 for p in tps): runok = 'run-confirmed (read from the matched site)'
            tc = sorted(T.by.get(c, [])); tm = sorted(T.by.get(m, []))
            def fmt(vs):
                L_ = []
                for rk, pa, pb, top, sec, off, tier in vs[:5]:
                    ea, eb = entry(imgs[rk], pa), entry(T, pb)
                    L_.append('%s %X[%s+%X]->%X[%s+%X] ctx %d/%d%s' % (rk.replace('P010', ''), pa, '%X' % ea if ea is not None else '?', pa - (ea or 0),
                              pb, '%X' % eb if eb is not None else '?', pb - (eb or 0), top, sec, (' rec+%d' % off) if off else ''))
                return ', '.join(L_)
            e = '%s: %s%s%s; cur %s sites %s; cm %X sites %s; refs %s' % (part, res, (' [' + basis + ']') if basis else '', (' ' + runok) if runok else '', '%X' % c if c is not None else 'none',
                    ','.join('%X' % x for x in tc[:6]) or '-', m, ','.join('%X' % x for x in tm[:6]) or '-', ','.join(nref) or 'none')
            for k2, v2 in sorted(votes.items(), key=lambda kv: -len(kv[1])):
                e += '; ->%s ' % ('cur' if k2 == c else 'cm' if k2 == m else '%X' % k2) + fmt(v2)
            for nm in ('cur', 'cm'):
                if ident[nm]: e += '; %s code is %s' % (nm, '/'.join('%s(%s)' % (n, ','.join(sorted(v))) for n, v in ident[nm].items()))
            if weak: e += '; weak ' + ','.join('%X:%s:%X->%X(%d/%d)' % (ta, rk.replace('P010', ''), pa, pb, top, sec) for ta, (rk, pa, pb, top, sec, off, tier) in weak[:4])
            if run: e += '; run ' + ' / '.join(run)
            pres[part] = res; evs.append(e)
        # a part left open follows a decided part of the same record (same distance in cur and cm)
        for p in parts:
            if pres[p] in ('keep_current', 'move') or pres[p].startswith('other:'): continue
            for q in parts:
                if q == p or not (pres[q] in ('keep_current', 'move')): continue
                if None not in (cur.get(p), cur.get(q)) and cur[p] - cur[q] == cm[p] - cm[q] and abs(cur[p] - cur[q]) <= 64:
                    was = pres[p]; pres[p] = pres[q]
                    evs[parts.index(p)] = evs[parts.index(p)].replace('%s: %s' % (p, was), '%s: %s [follows %s: same record, %+d in both]' % (p, pres[q], q, cur[p] - cur[q]), 1)
                    break
        rs = set(pres.values())
        new = ''
        if not parts: verdict = 'no_evidence'
        elif rs == {'keep_current'}: verdict = 'keep_current'
        elif rs == {'move'}: verdict = 'move'; new = r['code-matched']
        elif rs <= {'move', 'keep_current'} or (all(v in ('move', 'keep_current') or v.startswith('other:') for v in rs)):
            verdict = 'other_address'
            nw = dict(cur)
            for p, v in pres.items():
                if v == 'move': nw[p] = cm[p]
                elif v.startswith('other:'): nw[p] = int(v[6:], 16)
            new = ' '.join('%s=0x%X' % (k, nw[k]) for k in sorted(nw))
        else: verdict = 'no_evidence'
        if stale: evs.insert(0, 'NOTE XDF now has %s' % ' '.join('%s=0x%X' % kv for kv in sorted(xcur.items())))
        out.append(dict(definition=r['definition'], object=O, current=r['current'], code_matched=r['code-matched'],
                        verdict=verdict, new=new, evidence=' | '.join(evs)))
        print(r['program'], O, verdict, new, '::', ' | '.join(evs), flush=True)
    print(collections.Counter(o['verdict'] for o in out))
    if a.csv:
        os.makedirs(os.path.dirname(a.csv), exist_ok=True)
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0]), lineterminator='\n'); w.writeheader(); w.writerows(out)


if __name__ == '__main__':
    import resolve          # pickle the cache under the module name, usable from probe.py
    resolve.main()
