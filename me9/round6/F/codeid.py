"""Round 6 F: which address the code reads for an object, and what object a place is, by code
matching (method of round5/C/resolve.py: masked-instruction context, accepted when >= 10 words
and >= 3 ahead of the runner-up, or >= 7 with no rival at the same routine offset; always mutual).

forward(T, name, parts)  -> votes {T address: [(ref, R pc, T pc, ctx, second, rec offset)]}
                            from the reference images whose XDF has the object once (Focus RS: only
                            when its XDF part sits at the focus.a2l address).
reverse(T, addr, table)  -> {name: set(refs)}: the names the reference code that matches T's code
                            forming addr forms (Focus: focus.a2l names; Volvo: XDF names defined once
                            and alone on their address).
access(T, pc)            -> load/store width of the instruction at pc ('lbz' ...).
"""
import os, sys, re, collections
ME9 = r'D:\Foundation\emulators\me9'
for p in (ME9, os.path.join(ME9, 'xdfcheck'), os.path.join(ME9, 'round5', 'C'), os.path.dirname(os.path.abspath(__file__))):
    sys.path.insert(0, p)
import xdfcheck as X
import resolve as RS
import objs as OB

IM = RS.load_all()
FOCUS = RS.FOCUS
FA2L, FBYNAME = RS.focus_a2l()
OBJS = {k: OB.objects(os.path.join(X.XDFDIR, im.xdf)) for k, im in IM.items()}
PROG_OF = {im.xdf: k for k, im in IM.items()}


def _names(k):
    cnt = collections.Counter(o[1] for o in OBJS[k])
    d = collections.defaultdict(set)
    for uid, n, t, kind, info, desc in OBJS[k]:
        if k != FOCUS and cnt[n] > 1: continue
        for v in info.values(): d[v['addr']].add(n)
    if k == FOCUS:
        for ad, ns in FA2L.items(): d[ad].update(ns)
    else:
        for ad in [ad for ad, ns in d.items() if len(ns) > 1]: del d[ad]
    return d


NAMES = {k: _names(k) for k in IM}
def _single(k):
    cnt = collections.Counter(x[1] for x in OBJS[k])
    return {o[1]: o[4] for o in OBJS[k] if cnt[o[1]] == 1}


SINGLE = {k: _single(k) for k in IM}

OPS = {32: 'lwz', 33: 'lwzu', 34: 'lbz', 35: 'lbzu', 40: 'lhz', 41: 'lhzu', 42: 'lha', 43: 'lhau', 14: 'addi(ptr)',
       36: 'stw', 38: 'stb', 44: 'sth', 48: 'lfs', 50: 'lfd'}


def access(T, pc):
    v = int.from_bytes(T.f[pc:pc + 4], 'big')
    return OPS.get(v >> 26, 'op%d' % (v >> 26))


def ok_match(A, pa, B):
    b = RS.best(A, pa, B)
    if not b: return None
    pb, top, sec = b
    if not RS.accept(top, sec, A, pa, B, pb): return None
    bb = RS.best(B, pb, A)
    if bb is None or bb[0] != pa: return None
    return pb, top, sec


def heads_of(R, info, part):
    """R sites forming the part: exact; for a table also the record header / another part."""
    ra = info[part]['addr']
    if ra in R.by: return [(ra, 0)]
    if len(info) > 1:
        lo = min(v['addr'] for v in info.values())
        cands = {v['addr'] for p2, v in info.items() if p2 != part and v['addr'] < ra} | {lo - d for d in range(1, 5)}
        for h in sorted(cands, reverse=True):
            if h in R.by: return [(h, ra - h)]
    return []


def forward(tk, name, parts=None, refs=None):
    T = IM[tk]; out = {}
    for part in parts or ('z', 'x', 'y'):
        votes = collections.defaultdict(list); weak = []
        for rk, R in IM.items():
            if rk == tk or (refs and rk not in refs): continue
            info = SINGLE[rk].get(name)
            if not info or part not in info: continue
            if rk == FOCUS and name in FBYNAME and not any(FBYNAME[name] <= v['addr'] <= FBYNAME[name] + 8 for v in info.values()):
                continue
            for h, off in heads_of(R, info, part):
                for pa in R.by[h]:
                    b = RS.best(R, pa, T)
                    if not b: continue
                    pb, top, sec = b
                    m = ok_match(R, pa, T)
                    rec = (rk, pa, pb, top, sec, off)
                    if m and m[0] == pb: votes[T.sites[pb] + off].append(rec)
                    else: weak.append((T.sites[pb] + off, rec))
        out[part] = (dict(votes), weak)
    return out


def reverse(tk, addr, lo=None):
    """Names formed by the reference code matched to T's code forming addr (or, for a table part,
    T's code forming its record header lo-1..lo-4 when nothing forms addr itself)."""
    T = IM[tk]; found = collections.defaultdict(set); sites = []
    hs = [(addr, 0)] if addr in T.by else []
    if not hs and lo is not None:
        for h in range(lo - 1, lo - 5, -1):
            if h in T.by: hs = [(h, addr - h)]; break
    for h, off in hs:
        for pt in T.by[h]:
            sites.append((pt, access(T, pt), off))
            for rk, R in IM.items():
                if rk == tk: continue
                m = ok_match(T, pt, R)
                if not m: continue
                ra = R.sites[m[0]] + off
                for n in NAMES[rk].get(ra, ()): found[n].add(rk.replace('P010', ''))
                if rk == FOCUS and not NAMES[rk].get(ra):
                    # Focus place with no exact A2L name: the A2L object whose record starts within 8 bytes below
                    for d in range(1, 9):
                        for n in FA2L.get(ra - d, ()): found['%s(+%d)' % (n, d)].add('FOCUS')
    return dict(found), sites


def fmt_votes(v):
    return ', '.join('%X<-%s' % (a, ','.join(sorted({r[0].replace('P010', '') for r in rs}))) for a, rs in sorted(v.items(), key=lambda kv: -len(kv[1])))
