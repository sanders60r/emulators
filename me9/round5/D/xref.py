"""Find code references to flash/RAM addresses in an ME9 image (round 5, part D).
Scans every aligned word as an instruction: lis rX,hi followed (within 12 instructions, same rX)
by addi/ori/lwz/lhz/lha/lbz/stw/sth/stb/la with the low half; also raw 32-bit pointer words and
r13 / r2 small-data offsets (r13 base and r2 base given by --r13 / --r2).
    python xref.py IMAGE ADDR_HEX [ADDR_HEX ...] [--r13 HEX] [--r2 HEX] [--win LO HI]
Prints each hit with the instruction and a few instructions of context."""
import sys, struct, argparse, capstone

md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)


def s16(v): return v - 0x10000 if v & 0x8000 else v


def scan(img, targets, r13=None, r2=None, win=None):
    """{target: [(insn_addr, kind)]} where target hits if the computed effective address is inside
    [target, target+span) with span given per target ((addr, span) tuples)."""
    W = lambda a: struct.unpack_from('>I', img, a)[0]
    n = len(img) - 4
    hits = {t: [] for t in targets}

    def note(ea, at, kind):
        for (t, span) in targets:
            if t <= ea < t + span: hits[(t, span)].append((at, kind, ea))
    lo, hi = win or (0, n)
    for a in range(lo, min(hi, n), 4):
        w = W(a)
        op = w >> 26
        if op == 15 and (w >> 16) & 31 == 0:          # lis rD,imm (addis rD,0,imm)
            rd = (w >> 21) & 31; up = (w & 0xFFFF) << 16
            for k in range(1, 13):
                b = a + 4 * k
                if b > n: break
                w2 = W(b); op2 = w2 >> 26; ra = (w2 >> 16) & 31; rd2 = (w2 >> 21) & 31
                if op2 in (14, 32, 34, 40, 42, 36, 38, 44, 33, 35, 41, 43, 37, 39, 45, 48, 50, 52, 54) and ra == rd:
                    note((up + s16(w2 & 0xFFFF)) & 0xFFFFFFFF, b, 'lis@%X+d' % a)
                if op2 == 24 and ra == rd and False: pass
                if op2 == 24 and ((w2 >> 21) & 31) == rd:  # ori rA,rS,imm  (rS = bits 21..25)
                    note(up | (w2 & 0xFFFF), b, 'lis@%X|ori' % a)
                # the register is overwritten: stop
                if op2 in (14, 15, 32, 34, 40, 42, 24) and rd2 == rd and not (op2 == 24 and ra != rd):
                    if op2 != 24: break
        if op in (14, 32, 34, 40, 42, 36, 38, 44, 48, 50) :
            ra = (w >> 16) & 31
            if r13 is not None and ra == 13: note((r13 + s16(w & 0xFFFF)) & 0xFFFFFFFF, a, 'r13')
            if r2 is not None and ra == 2: note((r2 + s16(w & 0xFFFF)) & 0xFFFFFFFF, a, 'r2')
        note(w, a, 'word')
    return hits


def ctx(img, a, before=6, after=10):
    out = []
    for i in md.disasm(img[a - 4 * before:a + 4 * after], a - 4 * before):
        out.append('%06X%s %-8s %s' % (i.address, '*' if i.address == a else ' ', i.mnemonic, i.op_str))
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('image'); ap.add_argument('addr', nargs='+')
    ap.add_argument('--r13'); ap.add_argument('--r2'); ap.add_argument('--span', default='1')
    ap.add_argument('--ctx', type=int, default=1)
    a = ap.parse_args()
    img = open(a.image, 'rb').read()
    tg = [(int(x, 16), int(a.span, 16)) for x in a.addr]
    h = scan(img, tg, int(a.r13, 16) if a.r13 else None, int(a.r2, 16) if a.r2 else None)
    for t, L in h.items():
        print('== 0x%X (+%X): %d refs' % (t[0], t[1], len(L)))
        for at, kind, ea in L:
            print('  %06X %s -> %X' % (at, kind, ea))
            if a.ctx and kind != 'word':
                for l in ctx(img, at): print('      ' + l)


if __name__ == '__main__':
    main()
