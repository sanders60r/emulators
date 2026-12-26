"""Recursive-descent walk of the ME9 image: walk.py [BIN] OUT.pkl -> {addr: (mnemonic, operands)}.
Seeds: both ETR tables (0x0, 0x80000), the classic vectors and words that point at a stwu r1 prologue."""
import sys, struct, pickle, capstone, collections
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import BIN
B = sys.argv[1] if len(sys.argv) > 2 else BIN
OUT = sys.argv[-1]
f = open(B, 'rb').read(); N = len(f)
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
md.detail = True
W = lambda a: struct.unpack('>I', f[a:a+4])[0]
code = {}; work = []
def add(a, why):
    if 0 <= a < N and a % 4 == 0 and a not in code: work.append(a)
# ETR tables (0x0, 0x80000) + classic vectors
for base in (0x0, 0x80000):
    for k in range(32):
        w = W(base + 8*k)
        if w >> 26 == 18: add(w & 0x03FFFFFC if w & 2 else base + 8*k + ((w & 0x03FFFFFC) ^ 0x02000000) - 0x02000000, 'etr')
for v in range(0x100, 0x2000, 0x100): add(v, 'vec')
# prologue candidates referenced by pointers
for a in range(0, N - 4, 4):
    w = W(a)
    if w < N and w % 4 == 0 and w > 0x100:
        p = W(w)
        if p >> 16 == 0x9421: add(w, 'ptr')        # stwu r1,-x(r1)
extra = 0
while work:
    a = work.pop()
    while 0 <= a < N and a not in code:
        if W(a) in (0xFFFFFFFF, 0): break
        ins = next(md.disasm(f[a:a+4], a), None)
        if ins is None: break
        code[a] = (ins.mnemonic, ins.op_str)
        m = ins.mnemonic
        tgt = None
        if m.startswith('b') and not m.startswith(('bctr', 'blr', 'bdnzlr', 'bdzlr')) and ins.operands:
            op = ins.operands[-1]
            if op.type == capstone.ppc.PPC_OP_IMM: tgt = op.imm
        if tgt is not None: add(tgt, 'br')
        if m in ('b', 'ba', 'blr', 'bctr', 'rfi', 'bctrl' if False else '__') or m == 'blr': break
        if m in ('b', 'ba', 'bctr', 'rfi', 'blr'): break
        a += 4
pickle.dump(code, open(OUT, 'wb'))
lo = min(code); hi = max(code)
print('instructions', len(code), 'range %X-%X' % (lo, hi))
