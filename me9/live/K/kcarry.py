"""Carry Focus RS (focus.a2l) knock-control RAM measurements to P010G210 by code match (live, part K).

For every measurement of interest the Focus code that accesses any byte of it (r13 / r2 small-data
or lis+d addressing, xport.ea_at) is taken with xport.window (6 before / 4 after, displacements and
branch targets masked) and looked up in the P010G210 image; a unique hit gives the address the
G210 instruction uses, minus the element offset, as a vote for the G210 base address.
Writes and stores (stb/sth/stw) are counted separately: a write-site vote is the strongest proof.
    python kcarry.py            -> table on stdout, kcarry.json next to this script
"""
import os, sys, re, json, struct, collections, capstone
HERE = os.path.dirname(os.path.abspath(__file__))
ME9 = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ME9)
import xport, enginerun, xdfcheck

A2L = r'D:\Foundation\ECU_File_Archive\A2L Files\ME9\_Software not named\focus.a2l'
R13 = 0x7FFFF0
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
SZ = {'UBYTE': 1, 'SBYTE': 1, 'UWORD': 2, 'SWORD': 2, 'ULONG': 4, 'SLONG': 4}
STORE = {36, 37, 38, 39, 44, 45}               # stw stwu stb stbu sth sthu

NAMES = ['wkr', 'wkrdy', 'wkrm', 'wkrma', 'wkrv', 'wkrmv', 'wkrmav', 'dwkr', 'dwkrz', 'dwkrmsw', 'wkrk',
         'wkrdyv', 'wkrdya', 'wkrdyaa', 'wkrdyti', 'wkra', 'wkrav', 'wkratst', 'wkr_tst', 'wkrlz', 'wkrlzofv',
         'krdwsw', 'krfkw', 'krfkwz', 'krmxw', 'krvfswz', 'krvfwz', 'zkrvf', 'B_kr', 'B_kra', 'B_krdws', 'B_kl',
         'B_tmkr', 'B_krldy', 'B_krldya', 'B_krvf', 'B_kfzk', 'B_wkral', 'B_nmxkr', 'dzwzk', 'dzwkg',
         'dzwlamfaw', 'zwbas', 'zzylkr', 'ke', 'kek', 'virkr', 'ikr_w', 'rkr_w', 'rkrn_w', 'lkr_w', 'kral1_w',
         'kral2_w', 'kral3_w', 'lamfawkr_w']


def a2l_meas(names):
    t = open(A2L, encoding='latin-1').read()
    want = {n.lower() for n in names}
    out = {}
    for m in re.finditer(r'/begin MEASUREMENT(.*?)/end MEASUREMENT', t, re.S):
        b = m.group(1)
        tok = re.findall(r'"[^"]*"|\S+', b)
        if tok[0].lower() not in want: continue
        a = re.search(r'ECU_ADDRESS\s+(0x[0-9A-Fa-f]+)', b)
        n = re.search(r'ARRAY_SIZE\s+(\d+)', b) or re.search(r'MATRIX_DIM\s+(\d+)', b)
        bm = re.search(r'BIT_MASK\s+(0x[0-9A-Fa-f]+)', b)
        out[tok[0]] = dict(name=tok[0], desc=tok[1].strip('"'), dtype=tok[2], conv=tok[3],
                           address=int(a.group(1), 16), n=int(n.group(1)) if n else 1,
                           bitmask=int(bm.group(1), 16) if bm else None)
    return out


def r2of(f):
    for a in range(0, 0x200000 - 8, 4):
        w, w2 = struct.unpack_from('>II', f, a)
        if w >> 26 == 15 and (w >> 21) & 31 == 2 and (w >> 16) & 31 == 0 and w2 >> 26 == 14 and (w2 >> 21) & 31 == 2:
            v = ((w & 0xFFFF) << 16) + xport.s16(w2 & 0xFFFF)
            if v > 0x400000: return v & 0xFFFFFFFF


def all_eas(f, r2):
    """{pc: ea} for every addressing instruction in the code area."""
    out = {}
    for pc in range(0, min(len(f), 0x200000), 4):
        a = xport.ea_at(f, pc, r2, R13)
        if a is not None and 0x7F0000 <= a < 0x810000: out[pc] = a
    return out


def dis(f, pc, n=1):
    return '; '.join('%s %s' % (i.mnemonic, i.op_str) for i in md.disasm(f[pc:pc + 4 * n], pc))


def main():
    G = enginerun.programs()
    G = dict(G) if not isinstance(G, dict) else G
    gpath = G['P010G210']
    ff = open(xdfcheck.FOCUS_BIN, 'rb').read(); gf = open(gpath, 'rb').read()
    fr2, gr2 = r2of(ff), r2of(gf)
    print('Focus r2 %X  G210 r2 %X  r13 %X' % (fr2, gr2, R13))
    gidx = xport.index(gf)
    fea = all_eas(ff, fr2)
    meas = a2l_meas(NAMES)
    res = {}
    for name in NAMES:
        e = meas.get(name)
        if not e: print('-- %s not in A2L' % name); continue
        size = SZ[e['dtype']] * e['n']
        lo = e['address']
        votes = collections.defaultdict(lambda: dict(w=[], r=[]))
        nsites = 0; unmatched = 0
        for pc, a in fea.items():
            if not (lo <= a < lo + size): continue
            nsites += 1
            w = xport.window(ff, pc)
            h = xport.find(gidx, w) if w else []
            if len(h) != 1: unmatched += 1; continue
            ga = xport.ea_at(gf, h[0], gr2, R13)
            if ga is None: unmatched += 1; continue
            op = struct.unpack_from('>I', ff, pc)[0] >> 26
            base = ga - (a - lo)
            votes[base]['w' if op in STORE else 'r'].append(dict(focus_pc='%06X' % pc, g_pc='%06X' % h[0],
                                                                 off=a - lo, ins=dis(gf, h[0])))
        ranked = sorted(votes.items(), key=lambda kv: -(3 * len(kv[1]['w']) + len(kv[1]['r'])))
        res[name] = dict(e, sites=nsites, unmatched=unmatched,
                         votes=[dict(g210='0x%X' % b, writes=v['w'], reads=v['r']) for b, v in ranked])
        top = ', '.join('0x%X(w%d r%d)' % (b, len(v['w']), len(v['r'])) for b, v in ranked[:3])
        print('%-10s focus 0x%X x%d %s  sites %d unmatched %d -> %s' % (name, lo, e['n'], e['dtype'], nsites,
                                                                       unmatched, top or 'NONE'))
        sys.stdout.flush()
    json.dump(res, open(os.path.join(HERE, 'kcarry.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
