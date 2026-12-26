"""Round 6 G: dump XDF placements (uniqueid, parts) of the given objects in every ME9 XDF and the focus.a2l address.
    python dump.py OBJ[,OBJ...]"""
import os, sys, re
ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9); sys.path.insert(0, os.path.join(ME9, 'round5', 'C'))
import xdfcheck as X, resolve as RS

def xdf_uids(path):
    """name -> [(uniqueid, title)] from the XDF."""
    x = open(path, encoding='latin-1').read(); d = {}
    for kind in ('XDFTABLE', 'XDFCONSTANT'):
        for m in re.finditer(r'<%s\b([^>]*)>.*?</%s>' % (kind, kind), x, re.S):
            u = re.search(r'uniqueid="([^"]*)"', m.group(1)); t = re.search(r'<title>(.*?)</title>', m.group(0), re.S).group(1).strip()
            d.setdefault(t.split(' - ')[0].strip(), []).append((u.group(1) if u else '', t))
    return d

if __name__ == '__main__':
    objs = sys.argv[1].split(',')
    fa, fb = RS.focus_a2l()
    xdfs = sorted(f for f in os.listdir(X.XDFDIR) if f.startswith('ME9_') and f.endswith('.xdf'))
    for o in objs:
        print('==', o, 'focus.a2l', '%X' % fb[o] if o in fb else '-')
        for f in xdfs:
            p = os.path.join(X.XDFDIR, f); ob = {n: i for n, t, k, i in X.xdf_objects(p)}; u = xdf_uids(p)
            if o in ob:
                print('  %-34s %-10s %s  %s' % (f, X.BINS.get(f, '')[-8:], ' '.join('%s=%X/%db*%d%s' % (k, v['addr'], v['bits'], v['n'], 's' if v['signed'] else '') for k, v in sorted(ob[o].items())), u.get(o)))
