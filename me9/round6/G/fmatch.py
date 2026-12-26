"""Round 6 G: place one object in each Volvo program by the Focus RS code (A2L-backed), C's rules.

Forward: every Focus RS site that forms the object's focus.a2l record address (CHARACTERISTIC start
.. +8, or an XDF part address of it) is matched into target T (resolve.best; accepted by
resolve.accept = >=10 words and lead >=3, or >=7/no rival at the same routine offset; and mutual).
The T address formed + (Focus part address - Focus formed address) is the T part address.
Reverse: every T site forming the current XDF part addresses (or up to 4 bytes below the first) is
matched back into Focus RS and named by the focus.a2l object that holds the formed address.
    python fmatch.py OBJ [PROG,PROG...]"""
import os, sys, bisect, collections
ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9); sys.path.insert(0, os.path.join(ME9, 'round5', 'C'))
import xdfcheck as X, resolve as RS

VOLVO = ['P010BB00', 'P010C900', 'P010CA10', 'P010D500', 'P010D600', 'P010E300', 'P010E500', 'P010G210', 'V70_S27438']
_c = {}
def imgs():
    if 'i' not in _c: _c['i'] = RS.load_all()
    return _c['i']
def objs(k):
    if k not in _c:
        I = imgs()[k]; _c[k] = {n: i for n, t, kd, i in X.xdf_objects(os.path.join(X.XDFDIR, I.xdf))}
    return _c[k]
def a2l():
    if 'a' not in _c:
        by, bn = RS.focus_a2l(); _c['a'] = (by, bn, sorted(by))
    return _c['a']
def a2l_name(ad):
    """focus.a2l object at or just below ad (within 0x40) -> 'NAME+off'."""
    by, bn, keys = a2l(); i = bisect.bisect_right(keys, ad) - 1
    if i < 0 or ad - keys[i] > 0x40: return '?%X' % ad
    return '/'.join(by[keys[i]]) + ('' if ad == keys[i] else '+%d' % (ad - keys[i]))

def match(A, pa, B):
    """Accepted mutual match of A's site pa in B -> (B pc, ctx, second) or None (+ reason)."""
    b = RS.best(A, pa, B)
    if not b: return None, 'nocand'
    pb, top, sec = b
    if not RS.accept(top, sec, A, pa, B, pb): return None, 'weak %X %d/%d' % (pb, top, sec)
    bb = RS.best(B, pb, A)
    if not bb or bb[0] != pa: return None, 'notmutual %X %d/%d' % (pb, top, sec)
    return (pb, top, sec), ''

def ent(I, pc):
    e = RS.entry(I, pc); return '%X+%X' % (e, pc - e) if e is not None else '?'

def forward(O, T):
    """[(focus pc, T pc, ctx, sec, focus formed, T formed, delta)] delta = T addr - Focus addr."""
    F = imgs()['FOCUS']; Ti = imgs()[T]; by, bn, keys = a2l()
    fo = objs('FOCUS').get(O, {}); base = bn.get(O)
    H = set(range(base, base + 9)) if base is not None else set()
    for v in fo.values(): H.add(v['addr'])
    res, weak = [], []
    for h in sorted(H):
        for pa in F.by.get(h, []):
            m, why = match(F, pa, Ti)
            if m: res.append((pa, m[0], m[1], m[2], h, Ti.sites[m[0]], Ti.sites[m[0]] - h))
            else: weak.append('%X(%s)' % (pa, why))
    return res, weak

def reverse(O, T, addrs=None):
    F = imgs()['FOCUS']; Ti = imgs()[T]
    cur = objs(T).get(O, {})
    if addrs is None:
        addrs = sorted({v['addr'] for v in cur.values()})
        if addrs: addrs = sorted(set(addrs) | set(range(addrs[0] - 4, addrs[0])))
    out = []
    for a in addrs:
        for pt in Ti.by.get(a, []):
            m, why = match(Ti, pt, F)
            out.append((a, pt, (a2l_name(F.sites[m[0]]), m[0], m[1], m[2]) if m else why))
    return out

def forward_parts(O, T, exact_scalar=True):
    """Per XDF part of the Focus object: Focus sites forming the part address (or up to 4 bytes below it:
    record header / axis count) matched into T -> {part: [(focus pc, T pc, ctx, sec, T part address)]}."""
    F = imgs()['FOCUS']; Ti = imgs()[T]; fo = objs('FOCUS').get(O, {}); out = {}
    for k, v in sorted(fo.items()):
        L = []
        for h in range(v['addr'] - (0 if (exact_scalar and len(fo) == 1) else 4), v['addr'] + 1):
            for pa in F.by.get(h, []):
                m, why = match(F, pa, Ti)
                if m: L.append((pa, m[0], m[1], m[2], Ti.sites[m[0]] + v['addr'] - h, h))
        out[k] = L
    return out

def report(O, progs=VOLVO):
    F = imgs()['FOCUS']; fo = objs('FOCUS').get(O, {})
    print('#', O, 'focus a2l', '%X' % a2l()[1].get(O, -1), 'focus xdf', ' '.join('%s=%X' % (k, v['addr']) for k, v in sorted(fo.items())))
    for T in progs:
        cur = objs(T).get(O)
        print('==', T, 'cur', ' '.join('%s=%X' % (k, v['addr']) for k, v in sorted(cur.items())) if cur else 'not in XDF')
        res, weak = forward(O, T)
        for pa, pb, top, sec, h, t, d in res:
            new = ' '.join('%s=%X' % (k, v['addr'] + d) for k, v in sorted(fo.items()))
            print('  fwd F %X[%s] forms %X -> T %X[%s] forms %X ctx %d/%d => %s' % (pa, ent(F, pa), h, pb, ent(imgs()[T], pb), t, top, sec, new))
        if weak: print('  fwd unaccepted:', ' '.join(weak[:8]))
        for k, L in forward_parts(O, T).items():
            for pa, pb, top, sec, ta, h in L:
                print('  part %s: F %X[%s] forms %X -> T %X[%s] ctx %d/%d => %s=%X' % (k, pa, ent(F, pa), h, pb, ent(imgs()[T], pb), top, sec, k, ta))
        if cur:
            for a, pt, r in reverse(O, T):
                if isinstance(r, tuple): print('  rev T %X forms %X -> F %X[%s] ctx %d/%d is %s' % (pt, a, r[1], ent(F, r[1]), r[2], r[3], r[0]))
                else: print('  rev T %X forms %X -> %s' % (pt, a, r))

if __name__ == '__main__':
    progs = sys.argv[2].split(',') if len(sys.argv) > 2 else VOLVO
    for O in sys.argv[1].split(','): report(O, progs)

def vals(T, part, addr):
    """Physical values of a part (Focus XDF layout) at addr in image T."""
    I = imgs()[T]
    return X.values(I.f, dict(part, addr=addr))

def fmtl(v): return '[' + ' '.join('%.4g' % x for x in v) + ']' if v else str(v)

def sanity(O, T, new, layout='FOCUS'):
    """new: {part: addr}. Prints header bytes, values, monotonic check, Focus values."""
    fo = objs(layout)[O]; F = imgs()['FOCUS']; ff = objs('FOCUS')[O]; I = imgs()[T]
    for k, a in sorted(new.items()):
        p = fo[k]; v = vals(T, p, a); fv = X.values(F.f, ff[k]) if k in ff else None
        mono = ''
        if k in 'xy' and v: mono = ' monotonic' if all(b > a_ for a_, b in zip(v, v[1:])) else ' NOT-monotonic'
        print('    %s %s=%X hdr-2..-1 %s: %s%s | Focus %s' % (T, k, a, I.f[a - 2:a].hex(), fmtl(v), mono, fmtl(fv)))
