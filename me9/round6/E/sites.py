"""Find code that builds a flash address (lis/addi or lis/ori pair, base 0x400000) within a window,
then show the disassembly around it. sites.py PROG ADDR_HEX [WINDOW] [CONTEXT_BEFORE] [AFTER]"""
import sys, capstone
from edis import img
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
def find(f, target, win=0, lo=0x10000, hi=0x1C0000):
    """yield (addr_of_addi, built_value) for lis rA,H ; ... addi rB,rA,L (within 8 insns)."""
    out = []
    for a in range(lo, min(hi, len(f)) - 4, 4):
        w = int.from_bytes(f[a:a+4], 'big')
        if w >> 26 != 15 or (w >> 16) & 31 != 0: continue   # lis rD, imm
        rd = (w >> 21) & 31; H = w & 0xFFFF
        for b in range(a + 4, a + 36, 4):
            v = int.from_bytes(f[b:b+4], 'big')
            op = v >> 26
            if op in (14, 24) and (v >> 16) & 31 == rd:          # addi / ori rX, rD, L
                L = v & 0xFFFF
                val = (H << 16) + (L - 0x10000 if (op == 14 and L & 0x8000) else L)
                if abs(val - 0x400000 - target) <= win: out.append((b, val - 0x400000))
                break
    return out
if __name__ == '__main__':
    f = img(sys.argv[1]); t = int(sys.argv[2], 16)
    win = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0
    nb = int(sys.argv[4]) if len(sys.argv) > 4 else 4; na = int(sys.argv[5]) if len(sys.argv) > 5 else 6
    for b, v in find(f, t, win):
        print('--- site %06X builds %06X' % (b, v))
        for i in md.disasm(f[b - 4*nb:b + 4*na], b - 4*nb):
            print('  %06X  %-8s %s' % (i.address, i.mnemonic, i.op_str))
