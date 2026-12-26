"""Debug helper for resolve.py: every reference site of an object in the other programs and its
best match in the target, with context lengths.   python probe.py PROGRAM OBJECT [part]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import resolve as RS, xdfcheck as X

prog, obj = sys.argv[1], sys.argv[2]; part = sys.argv[3] if len(sys.argv) > 3 else 'z'
imgs = RS.load_all(); T = imgs[prog]
for rk, R in imgs.items():
    if rk == prog: continue
    o = {n: i for n, t, k, i in X.xdf_objects(os.path.join(X.XDFDIR, R.xdf))}.get(obj, {}).get(part)
    if not o: continue
    ra = o['addr']
    print(rk, 'addr %X' % ra, 'sites', ' '.join('%X' % p for p in R.by.get(ra, [])))
    for pa in R.by.get(ra, []):
        b = RS.best(R, pa, T)
        if not b: print('   %X no candidate' % pa); continue
        pb, top, sec = b; bb = RS.best(T, pb, R)
        print('   %X -> %X forms %X ctx %d second %d back %s' % (pa, pb, T.sites[pb], top, sec, bb and '%X ctx %d/%d' % bb))
