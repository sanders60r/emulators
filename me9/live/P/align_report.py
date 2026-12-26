"""Routine-level alignment (pc.align, register-insensitive shapes) of the Focus RS writers used in
P.md with their P010G210 counterparts, and the G210 address formed at each aligned Focus access
of the named variables.   python align_report.py"""
import pc

PAIRS = [  # (what, Focus entry, G210 entry, {name: Focus address})
    ('intake model integrator (pslm_w)', 0x10E238, None, dict(pslm_w=0x7FADA2, psfglm_w=0x7FAD9E, dpsfglm_w=0x7FAD9A, rlfgroh_w=0x7FAD40, pbrint_w=0x7FAD04, fupsrl_w=0x803556, psmx_w=0x7FAD12)),
    ('ps_w := pslm_w', 0x10E424, None, dict(ps_w=0x7FBC68, pslm_w=0x7FADA2, psfg_w=0x7FADB4)),
    ('gangi (BBGANG)', 0xB83D4, None, dict(gangi=0x80411A, B_autget=0x7FAB62, B_vnull=0x7FAB49, gangauti=0x8043C9, nmot_w=0x7FB79E, vfzg_w=0x7FB220, B_gangr=0x7FB413)),
]
GENT = {0x10E238: 0x11B78C, 0x10E424: 0x11B8C4, 0xB83D4: 0x13D630}   # a G210 site inside the routine


def main():
    for what, fe, ge, names in PAIRS:
        ge = ge or pc.entry('G', GENT[fe])
        m, r, la, lb = pc.align(fe, ge)
        print('== %s: Focus %X (%d) ~ G210 %X (%d) ratio %.3f' % (what, fe, la, ge, lb, r))
        acc = pc.access('F', list(names.values()))
        for n, a in names.items():
            got = {}
            for p, s in acc[a]:
                if pc.entry('F', p) != fe: continue
                q = m.get(p); t = pc.ea('G', q) if q is not None else None
                got.setdefault('0x%06X' % t if t is not None else 'unaligned', []).append('%X%s' % (p, s[0]))
            print('  %-10s F 0x%06X -> %s' % (n, a, got))


if __name__ == '__main__':
    main()
