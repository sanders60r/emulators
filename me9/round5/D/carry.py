"""Carry a RAM address from reference programs (where VIDA's identifier table or the Ford A2L
gives it) to a target program by code match: xport.py's window (6 before / 4 after, 16-bit
displacements and branch targets masked) around every access in the reference, looked up in the
target; a unique hit votes for the address the target instruction uses. r13 = 0x7FFFF0 in all
ten images (lis r13,0x80 / addi r13,r13,-0x10 at reset), r2 from the second r2 load.
    python carry.py               -> report of all jobs (round 5, part D)
Also lists every access of the carried address in the target with the bit operations seen
(andi./rlwinm/ori/rlwimi masks), for the bit-flag channels."""
import os, sys, struct, collections, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import xport, enginerun

FOCUS = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\_Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin'
G200 = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S27438 - 3X25T00\0261209108_xRom v70.bin'
P = dict(enginerun.programs()); P['PS50F100'] = FOCUS; P['P020G200'] = G200
R13 = 0x7FFFF0
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)

# reference addresses: (program, address, source)
REFS = {
    'B_ldimxr': [('P010CA10', 0x8034AD, 'VIDA 0x15DE/0x15DF RAM bit 2/3'), ('P010D600', 0x8034BD, 'VIDA'),
                 ('P010E300', 0x8034C7, 'VIDA'), ('P010E500', 0x8034C7, 'VIDA'), ('P010G210', 0x803327, 'VIDA'),
                 ('PS50F100', 0x803511, 'A2L B_ldimxn/B_ldimxp masks 4/8')],
    'ldagrid': [('P010C900', 0x8034AE, 'VIDA 0x1599'), ('P010CA10', 0x8034AE, 'VIDA'), ('P010D500', 0x8034BE, 'VIDA'),
                ('P010D600', 0x8034BE, 'VIDA'), ('P010E300', 0x8034C8, 'VIDA'), ('P010E500', 0x8034C8, 'VIDA'),
                ('P010G210', 0x803328, 'VIDA'), ('PS50F100', 0x803512, 'A2L stldia')],
    'b_lrs': [('P010C900', 0x804364, 'VIDA 0x1048 bit 5'), ('P010CA10', 0x804414, 'VIDA'), ('P010D500', 0x80441D, 'VIDA'),
              ('P010D600', 0x8044CD, 'VIDA'), ('P010E300', 0x8045EA, 'VIDA'), ('P010E500', 0x8046C2, 'VIDA'),
              ('P010G210', 0x804518, 'VIDA'), ('PS50F100', 0x7FAA45, 'A2L B_lrs mask 1')],
}
JOBS = [('B_ldimxr', 'P010BB00'), ('B_ldimxr', 'P010C900'), ('B_ldimxr', 'P010D500'), ('B_ldimxr', 'PS50F100'),
        ('ldagrid', 'P010BB00'), ('ldagrid', 'PS50F100'), ('b_lrs', 'P010BB00')]

_img, _idx = {}, {}


def img(p):
    if p not in _img: _img[p] = open(P[p], 'rb').read()
    return _img[p]


def r2of(f):
    best = None
    for a in range(0, 0x200000 - 8, 4):
        w, w2 = struct.unpack_from('>II', f, a)
        if w >> 26 == 15 and (w >> 21) & 31 == 2 and (w >> 16) & 31 == 0 and w2 >> 26 == 14 and (w2 >> 21) & 31 == 2:
            v = ((w & 0xFFFF) << 16) + xport.s16(w2 & 0xFFFF)
            if v > 0x400000: return v & 0xFFFFFFFF
            best = v
    return best


def idx(p):
    if p not in _idx: _idx[p] = xport.index(img(p))
    return _idx[p]


def carry(name, target):
    tf = img(target); tidx = idx(target); tr2 = r2of(tf)
    votes = collections.defaultdict(set)
    for prog, addr, src in REFS[name]:
        if prog == target: continue
        f = img(prog); r2 = r2of(f)
        for pc in xport.sites(f, r2, R13, {addr}).get(addr, []):
            w = xport.window(f, pc)
            if w is None: continue
            h = xport.find(tidx, w)
            if len(h) != 1: continue
            ta = xport.ea_at(tf, h[0], tr2, R13)
            if ta is not None: votes[ta].add((prog, pc, h[0]))
    return votes


def bitops(target, addr):
    """every access of addr in target and the bit masks applied right around it."""
    f = img(target); r2 = r2of(f)
    out = []
    for pc in xport.sites(f, r2, R13, {addr}).get(addr, []):
        ins = list(md.disasm(f[pc:pc + 4 * 4], pc))
        txt = '; '.join('%s %s' % (i.mnemonic, i.op_str) for i in ins[:3])
        out.append('%06X: %s' % (pc, txt))
    return out


def main():
    for name, target in JOBS:
        v = carry(name, target)
        ranked = sorted(v.items(), key=lambda kv: -len(kv[1]))
        print('== %s -> %s' % (name, target))
        for a, s in ranked[:4]:
            print('  0x%X votes %d from %s' % (a, len(s), ', '.join(sorted({p for p, _, _ in s}))))
        if ranked:
            for l in bitops(target, ranked[0][0])[:30]: print('     ' + l)
        sys.stdout.flush()


if __name__ == '__main__':
    main()
