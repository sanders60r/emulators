"""Carry Focus RS RAM addresses (focus.a2l) into P010G210 by code match (xport window, unique hit),
print votes per name.   python carry_names.py [name ...]"""
import sys, collections
import pc
sys.path.insert(0, pc.ME9); import a2lconv

DEF = ['ps_w', 'pslm_w', 'psfglm_w', 'dpsfglm_w', 'dpslm_w', 'pslmsm_w', 'psfg_w', 'pshfm_w', 'B_dssv',
       'rlfgroh_w', 'rlroh_w', 'pbrint_w', 'fupsrl_w', 'pirg_w', 'rl_w', 'mshfm_w', 'psmx_w', 'pvdkds_w',
       'pvd_w', 'pvdr_w', 'fpvdkds_w', 'pvdk_w', 'pu_w', 'pus_w', 'pur_w', 'pssol_w', 'plsol_w',
       'ldimn_w', 'ldimxak_w', 'ldimxrk_w', 'ldimxr_w', 'ldimx_w', 'lditv_w', 'ldimxa_w', 'gangi', 'gangi_temp', 'gangist']


def addr(n):
    for f, e in a2lconv.lookup(n):
        if f == 'focus.a2l': return e
    return None


def main(names):
    out = {}
    for n in names:
        e = addr(n)
        if not e: print('%-12s not in focus.a2l' % n); continue
        v = pc.carry_addr(e['address'])
        r = sorted(v.items(), key=lambda kv: -len(kv[1]))
        tot = sum(len(x) for x in v.values())
        nacc = len(pc.access('F', [e['address']])[e['address']])
        print('%-12s F %06X  %s' % (n, e['address'], '  '.join('G %06X:%d' % (a, len(s)) for a, s in r[:3]) or '-'),
              ' (%d/%d Focus sites matched)' % (tot, nacc), flush=True)
        out[n] = (e, r, tot, nacc)
    return out


if __name__ == '__main__':
    main(sys.argv[1:] or DEF)
