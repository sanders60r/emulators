"""Values at the current and proposed addresses (target XDF part layout) next to the Focus RS values."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G
PROPOSED = [  # (object, program, {part: new address})
    ('KLFZWMNST', 'P010E300', {'x': 0x1D3417, 'z': 0x1D341E}),
    ('CWKONLS', 'P010D500', {'z': 0x1D4076}),
    ('S6M0184', 'P010BB00', {'x': 0x1CF069, 'z': 0x1CF069}),
    ('KATBFXM', 'P010C900', {'x': 0x1D1706, 'z': 0x1D1710}),
    ('KATBFXM', 'P010CA10', {'x': 0x1D16E6, 'z': 0x1D16F0}),
    ('KATBFXM', 'P010D500', {'x': 0x1D0EEE, 'z': 0x1D0EF8}),
    ('KATBFXM', 'P010D600', {'x': 0x1D0EF0, 'z': 0x1D0EFA}),
    ('DRLSOLA', 'P010C900', {'z': 0x1C6524}),
    ('DRLSOLA', 'P010CA10', {'z': 0x1C6500}),
    ('DRLSOLA', 'P010D500', {'z': 0x1C89B0}),
    ('DRLSOLA', 'P010D600', {'z': 0x1C89B8}),
    ('DRLSOLA', 'P010E300', {'z': 0x1C8ADC}),
    ('DRLSOLA', 'P010BB00', {'z': 0x1C4AB4}),
    ('KLPRDKVSFL', 'P010E300', {'x': 0x1D29C6, 'z': 0x1D29CE}),
    ('KLPRDKVSOH', 'P010E300', {'x': 0x1D29D4, 'z': 0x1D29DC}),
    ('KLPRDKVSOL', 'P010E300', {'x': 0x1D29E6, 'z': 0x1D29EE}),
]
def run(O, T, new):
    to = G.objs(T)[O]; fo = G.objs('FOCUS')[O]; I = G.imgs()[T]
    print('##', O, T)
    for k in sorted(set(to) | set(new)):
        p = to.get(k) or fo[k]; fv = G.X.values(G.imgs()['FOCUS'].f, fo[k]) if k in fo else None
        for lab, a in (('cur', to[k]['addr'] if k in to else None), ('new', new.get(k))):
            if a is None: continue
            v = G.vals(T, p, a)
            mono = ''
            if k in 'xy' and v: mono = ' monotonic' if all(b > c for c, b in zip(v, v[1:])) else ' NOT-monotonic'
            print('   %s %s=%X cnt-byte(s) %s: %s%s' % (lab, k, a, I.f[a - 2:a].hex(), G.fmtl(v), mono))
        print('   Focus %s=%X: %s  (%db*%d eq %s)' % (k, fo[k]['addr'], G.fmtl(fv), p['bits'], p['n'], p['eq']))
if __name__ == '__main__':
    for O, T, new in PROPOSED: run(O, T, new)
