import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from patchcheck import *
def mags(sw, a, b):
    sa, _ = run(a); sb, _ = run(b); out = {}
    for name, addr, word in xml_channels(catalog.X(sw) + '_Params.xml'):
        i = behave.addr_to_idx(addr)
        if i is None: continue
        f = (lambda s: s[:, i].astype(int) | (s[:, i + 1].astype(int) << 8)) if word else (lambda s: s[:, i].astype(int))
        va, vb = f(sa), f(sb); d = np.abs(va - vb)
        if d.any(): out[name] = (int((d > 0).sum()), int(d.max()), int(np.abs(va).max()))
    return out
if __name__ == '__main__':
    sw, kind = sys.argv[1], sys.argv[2]
    a = open(catalog.B(sw), 'rb').read(); b = patched(kind, sw)
    for k, v in sorted(mags(sw, a, b).items(), key=lambda kv: -kv[1][1] / max(1, kv[1][2])): print('%-12s phases %3d  maxdiff %6d  of range %6d' % (k, *v))
