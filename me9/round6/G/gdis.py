"""Disassemble a range of an image with calibration-address annotations (sites from refs.static_refs).
    python dis.py PROG START END     (PROG: P010xxxx, V70_S27438, FOCUS; hex addresses)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G, capstone

def dis(P, s, e, out=print):
    I = G.imgs()[P]; md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
    for pc in range(s, e, 4):
        ins = list(md.disasm(I.f[pc:pc + 4], pc)); t = '%s %s' % (ins[0].mnemonic, ins[0].op_str) if ins else '.word %08X' % int.from_bytes(I.f[pc:pc+4], 'big')
        a = I.sites.get(pc)
        n = ''
        if a is not None:
            n = '  ; %X' % a
            if P == 'FOCUS': n += ' ' + G.a2l_name(a)
            else:
                nm = [k for k, v in G.objs(P).items() for p in v.values() if p['addr'] - 8 <= a <= p['addr']]
                n += ' xdf:' + ','.join(sorted(set(nm))[:3])
        out('%06X  %-40s%s' % (pc, t, n))

if __name__ == '__main__':
    dis(sys.argv[1], int(sys.argv[2], 16), int(sys.argv[3], 16))
