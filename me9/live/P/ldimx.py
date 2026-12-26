"""ldimx_w in P010G210 by routine alignment with the Focus RS boost-control I-part routine.
The xport window (carry_names.py) finds no unique hit for ldimx_w / lditv_w: the routine was
compiled with other register numbers. Here the whole Focus routine (entry 0x1369F8, holds every
ldimn/ldimxak/ldimxrk/ldimxr/ldimx/lditv access) and the P010G210 routine holding the logged
lditv_w 0x803310 / ldimxak_w 0x803308 are aligned instruction by instruction on a register-
insensitive shape (pc.shape); every Focus access inside an equal block votes with the address the
aligned P010G210 instruction forms.   python ldimx.py"""
import collections
import pc, carry_names as CN

NAMES = ['ldimn_w', 'ldimxak_w', 'ldimxrk_w', 'ldimxr_w', 'ldimx_w', 'lditv_w']


def main():
    FA = {n: CN.addr(n)['address'] for n in NAMES}
    acc = pc.access('F', list(FA.values()))
    ents = collections.Counter(e for L in acc.values() for p, _ in L for e in [pc.entry('F', p)] if e is not None)
    print('Focus routines with these accesses:', {'%X' % e: c for e, c in ents.items()})
    gl = pc.access('G', [0x803310, 0x803308])
    gents = collections.Counter(e for L in gl.values() for p, _ in L for e in [pc.entry('G', p)] if e is not None)
    print('P010G210 routines with lditv_w 0x803310 / ldimxak_w 0x803308:', {'%X' % e: c for e, c in gents.items()})
    res = {}
    for fe in ents:
        best = None
        for ge in gents:
            m, r, la, lb = pc.align(fe, ge)
            if best is None or r > best[1]: best = (ge, r, m, la, lb)
        ge, r, m, la, lb = best
        print('\nFocus %X (%d insns) ~ G210 %X (%d insns): shape ratio %.3f, %d aligned' % (fe, la, ge, lb, r, len(m)))
        for n, a in FA.items():
            for p, s in acc[a]:
                if pc.entry('F', p) != fe: continue
                q = m.get(p)
                ta = pc.ea('G', q) if q is not None else None
                print('  %-10s F %06X %s %06X -> G %s %s' % (n, a, s, p, '%06X' % q if q else '-',
                      '0x%06X' % ta if ta is not None else 'unaligned'))
                if ta is not None: res.setdefault(n, collections.Counter())[ta] += 1
    print('\nvotes:')
    for n in NAMES:
        print('  %-10s Focus 0x%06X -> %s' % (n, FA[n], dict((('0x%X' % k), v) for k, v in res.get(n, {}).items())))
    return res


if __name__ == '__main__':
    main()
