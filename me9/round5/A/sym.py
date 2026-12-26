"""Round 5 / A: small symbolic forward interpreter over PowerPC code, from a calibration load.

From a code site that loads a calibration scalar (or forms the address of a table), the
interpreter walks forward through straight-line code (conditional branches fall through and
are also followed once, unconditional branches are followed, a call ends volatile registers)
and tracks each register as a linear form  a * SYM + b  of one symbol: the calibration raw
value ('C') or a RAM variable ('R', name, address). It records relations:
  cmp    : a compare between a C form and an R form           -> same quantity, same scale
  store  : a C form stored to a RAM variable                    -> same quantity
  add    : C form + R form  (result then compared / stored)     -> C is a difference of R's unit
  sub    : R form - C form / C form - R form                    -> same factor (offset open)
  mul    : C * R  (result shifted, stored to R2)                -> C factor = F(R2) / F(R) / scale
  arg    : C (value or address) passed to a call (register, target)
Every load from r13 (small-data RAM) or a lis-formed RAM address is an R symbol named from the
A2L placement of the program (ME9_Disasm/out/a2l/<prog>_a2l_ram.csv, symbols.csv).
"""
import struct
from fractions import Fraction as Fr

R13 = 0x7ffff0


def sx16(v): return v - 0x10000 if v & 0x8000 else v


class Lin:
    __slots__ = ('kind', 'name', 'a', 'b', 'w', 'signed')

    def __init__(s, kind, name, a=Fr(1), b=Fr(0), w=None, signed=None):
        s.kind, s.name, s.a, s.b, s.w, s.signed = kind, name, Fr(a), Fr(b), w, signed

    def cp(s, **k):
        n = Lin(s.kind, s.name, s.a, s.b, s.w, s.signed)
        for kk, v in k.items(): setattr(n, kk, v)
        return n

    def __repr__(s): return '%s(%s)*%s%+g' % (s.kind, s.name, s.a, float(s.b))


class Combo:
    """result of an operation between a C form and an R form"""
    __slots__ = ('op', 'c', 'r', 'post_a', 'swap')

    def __init__(s, op, c, r, swap=False):
        s.op, s.c, s.r, s.post_a, s.swap = op, c, r, Fr(1), swap

    def __repr__(s): return 'Combo(%s,%r,%r,post*%s)' % (s.op, s.c, s.r, s.post_a)


LOADS = {34: (8, False), 35: (8, False), 40: (16, False), 41: (16, False), 42: (16, True), 43: (16, True), 32: (32, None), 33: (32, None)}
STORES = {38: 8, 39: 8, 44: 16, 45: 16, 36: 32, 37: 32}


def norm(a): return a - 0x400000 if 0x400000 <= a < 0x600000 else a


def run(img, start, init, ramname, steps=60, cal=None, r2=None, depth=0, seen=None):
    """init: dict reg -> Lin/int. Returns list of events (kind, pc, detail...)."""
    ev = []
    regs = dict(init)
    pc = start
    seen = seen if seen is not None else set()
    lastcmp = None
    for _ in range(steps):
        if pc in seen and depth > 0: break
        seen.add(pc)
        if pc + 4 > len(img): break
        w = struct.unpack_from('>I', img, pc)[0]
        op = w >> 26; rd = (w >> 21) & 31; ra = (w >> 16) & 31; rb = (w >> 11) & 31; imm = w & 0xFFFF
        g = regs.get
        nxt = pc + 4
        if op in (7, 8, 10, 11, 31, 21):
            srcs = (ra,) if op in (7, 8, 10, 11) else ((rd,) if op == 21 else (ra, rb))
            if op == 31 and ((w >> 1) & 0x3FF) in (824, 954, 922, 444, 24, 536, 792, 28, 60, 124, 284, 316, 412, 476): srcs = ()
            if op == 21 and not (((w >> 11) & 31) or ((w >> 1) & 31) != 31): srcs = ()   # clrlwi is not a use
            for r_ in srcs:
                v_ = regs.get(r_)
                if isinstance(v_, Lin) and v_.kind == 'C': ev.append(('use', pc, v_.signed, v_.w, op))
        if op in LOADS:
            bits, sg = LOADS[op]
            base = g(ra) if ra else 0
            val = None
            if ra == 13 or isinstance(base, int):
                ea = ((R13 if ra == 13 else base) + sx16(imm)) & 0xFFFFFFFF
                if 0x7F0000 <= ea < 0x810000:
                    nm = ramname(ea)
                    val = Lin('R', nm or '?%X' % ea, w=bits, signed=sg)
                    val.name = (nm, ea)
                elif cal and cal[0] <= norm(ea) < cal[1]:
                    val = Lin('C', cal[2], w=bits, signed=sg); val.name = (cal[2], norm(ea))
            if isinstance(base, Lin) and base.kind == 'P':   # pointer to calibration
                val = Lin('C', base.name, w=bits, signed=sg)
                val.name = (base.name, int(base.b) + sx16(imm))
            regs[rd] = val
            if op in (35, 41, 43, 33) and isinstance(base, int): regs[ra] = base + sx16(imm)
        elif op in STORES:
            v = g(rd); base = g(ra) if ra else 0
            ea = None
            if ra == 13: ea = (R13 + sx16(imm)) & 0xFFFFFFFF
            elif isinstance(base, int): ea = (base + sx16(imm)) & 0xFFFFFFFF
            if ea is not None and 0x7F0000 <= ea < 0x810000 and v is not None and not isinstance(v, int):
                ev.append(('store', pc, v, (ramname(ea), ea), STORES[op]))
        elif op == 14 or op == 15:   # addi / addis
            s = sx16(imm) << (16 if op == 15 else 0)
            v = g(ra) if ra else 0
            if isinstance(v, int):
                regs[rd] = (v + s) & 0xFFFFFFFF
                if cal and op == 14 and cal[0] <= norm(regs[rd]) < cal[1]: regs[rd] = Lin('P', cal[2], b=norm(regs[rd]))
            elif isinstance(v, Lin) and v.kind in ('C', 'R', 'F'): regs[rd] = v.cp(b=v.b + s * 1)
            elif isinstance(v, Lin) and v.kind == 'P': regs[rd] = v.cp(b=v.b + s)
            elif isinstance(v, Combo) and s == 0: regs[rd] = v
            else: regs[rd] = None
        elif op == 7:   # mulli
            v = g(ra); k = sx16(imm)
            if isinstance(v, Lin) and v.kind in ('C', 'R', 'F'): regs[rd] = v.cp(a=v.a * k, b=v.b * k)
            elif isinstance(v, Combo): v2 = Combo(v.op, v.c, v.r, v.swap); v2.post_a = v.post_a * k; regs[rd] = v2
            else: regs[rd] = None
        elif op in (10, 11):   # cmpli / cmpi
            lastcmp = (g(ra), sx16(imm) if op == 11 else imm)
            v = g(ra)
            if isinstance(v, Combo): ev.append(('combo_cmpi', pc, v, lastcmp[1]))
        elif op == 8:   # subfic
            v = g(ra); k = sx16(imm)
            if isinstance(v, Lin) and v.kind in ('C', 'R', 'F'): regs[rd] = v.cp(a=-v.a, b=k - v.b)
            else: regs[rd] = None
        elif op == 21:   # rlwinm
            sh = (w >> 11) & 31; mb = (w >> 6) & 31; me = (w >> 1) & 31
            v = g(rd)
            res = None
            if isinstance(v, (Lin, Combo)):
                if sh == 0 and me == 31:            # clrlwi: zero-extension
                    res = v if not isinstance(v, Lin) else v.cp()
                    if isinstance(res, Lin) and v.w and 32 - mb <= v.w: res.w = 32 - mb; res.signed = False
                elif mb == 0 and me == 31 - sh:   # slwi
                    res = scale(v, Fr(2) ** sh)
                elif sh and mb == 32 - sh and me == 31:   # srwi
                    res = scale(v, Fr(1, 2 ** (32 - mb)))
                elif sh == 0:                       # mask: keep for bit tests -> unknown
                    res = None
            regs[ra] = res
        elif op == 24 or op == 25:   # ori/oris
            v = g(rd)
            if imm == 0: regs[ra] = v
            elif isinstance(v, int): regs[ra] = v | (imm << (16 if op == 25 else 0))
            else: regs[ra] = None
        elif op == 28 or op == 29 or op == 26 or op == 27:
            regs[ra] = None
        elif op == 31:
            xo = (w >> 1) & 0x3FF
            A, B = g(ra), g(rb)
            if xo == 444:   # or / mr
                regs[ra] = g(rd) if rd == rb else None
            elif xo in (954, 922):   # extsb / extsh
                v = g(rd)
                if isinstance(v, Lin): v = v.cp(signed=True)
                regs[ra] = v
            elif xo in (0, 32):   # cmp / cmpl
                lastcmp = (A, B)
                rel = pair(A, B)
                if rel: ev.append(('cmp', pc, rel[0], rel[1], xo == 0))
                for X, Y in ((A, B), (B, A)):
                    if isinstance(X, Combo) and isinstance(Y, Lin) and Y.kind == 'R': ev.append(('combo_cmp', pc, X, Y))
            elif xo in (266, 40, 8, 10, 136, 138):   # add, subf
                regs[rd] = None
                if xo == 266 or xo == 10 or xo == 138:
                    rel = pair(A, B)
                    if rel: regs[rd] = Combo('add', rel[0], rel[1]); ev.append(('add', pc, rel[0], rel[1]))
                    elif isinstance(A, int) and isinstance(B, int): regs[rd] = (A + B) & 0xFFFFFFFF
                    elif isinstance(A, Lin) and isinstance(B, int) and A.kind == 'P': regs[rd] = A.cp(b=A.b + B)
                    elif isinstance(B, Lin) and isinstance(A, int) and B.kind == 'P': regs[rd] = B.cp(b=B.b + A)
                else:   # subf rd = rb - ra
                    rel = pair(A, B)
                    if rel:
                        cfirst = isinstance(B, Lin) and B.kind == 'C'   # C - R
                        regs[rd] = Combo('sub', rel[0], rel[1], swap=cfirst)
                        ev.append(('sub', pc, rel[0], rel[1], 'C-R' if cfirst else 'R-C'))
            elif xo in (235, 11, 75):   # mullw, mulhwu, mulhw
                regs[rd] = None
                rel = pair(A, B)
                if rel and xo == 235: regs[rd] = Combo('mul', rel[0], rel[1]); ev.append(('mul', pc, rel[0], rel[1]))
                elif isinstance(A, Lin) and A.kind == 'C' and xo == 235 and B is not None: ev.append(('mulx', pc, A, B))
                elif isinstance(B, Lin) and B.kind == 'C' and xo == 235 and A is not None: ev.append(('mulx', pc, B, A))
            elif xo in (459, 491):   # divwu, divw  rd = ra / rb
                regs[rd] = None
                rel = pair(A, B)
                if rel:
                    regs[rd] = Combo('div', rel[0], rel[1], swap=isinstance(A, Lin) and A.kind == 'C')
                    ev.append(('div', pc, rel[0], rel[1], 'C/R' if isinstance(A, Lin) and A.kind == 'C' else 'R/C'))
            elif xo == 824:   # srawi
                sh = rb; v = g(rd)
                regs[ra] = scale(v, Fr(1, 2 ** sh)) if isinstance(v, (Lin, Combo)) else None
            elif xo in (87, 279, 343, 23):   # lbzx lhzx lhax lwzx
                bits = {87: 8, 279: 16, 343: 16, 23: 32}[xo]
                P = A if isinstance(A, Lin) and A.kind == 'P' else (B if isinstance(B, Lin) and B.kind == 'P' else None)
                regs[rd] = Lin('C', P.name, w=bits, signed=(xo == 343)) if P else None
                if P: regs[rd].name = (P.name, 'idx')
            elif xo in (24, 536, 792):   # slw srw sraw
                regs[ra] = None
            elif xo == 104:   # neg
                v = g(ra); regs[rd] = v.cp(a=-v.a, b=-v.b) if isinstance(v, Lin) and v.kind in ('C', 'R', 'F') else None
            elif xo in (28, 60, 124, 284, 316, 412, 476):   # and andc nor eqv xor orc nand
                regs[ra] = None
            elif xo in (215, 407, 151):   # stbx sthx stwx
                pass
            elif xo == 339 or xo == 467:   # mfspr / mtspr
                if xo == 339: regs[rd] = None
            else:
                regs[rd] = None
        elif op == 18:   # b / bl
            li = w & 0x3FFFFFC
            if li & 0x2000000: li -= 0x4000000
            tgt = (pc + li) if not (w & 2) else li
            if w & 1:
                args = {r: regs.get(r) for r in range(3, 11) if regs.get(r) is not None}
                ev.append(('call', pc, tgt, args))
                for r in (0,) + tuple(range(3, 13)): regs.pop(r, None)
                regs[3] = Lin('F', tgt); regs[3].name = ('ret', tgt)
            else:
                nxt = tgt
        elif op == 16:   # bc
            bd = sx16(w & 0xFFFC)
            tgt = pc + bd
            if depth < 2 and tgt > pc:
                ev += run(img, tgt, regs, ramname, steps // 2, cal, r2, depth + 1, seen)
        elif op == 19:
            xo = (w >> 1) & 0x3FF
            if xo in (16, 528): break   # blr / bctr
        pc = nxt
    return ev


def scale(v, k):
    if isinstance(v, Lin) and v.kind in ('C', 'R', 'F'): return v.cp(a=v.a * k, b=v.b * k)
    if isinstance(v, Combo):
        n = Combo(v.op, v.c, v.r, v.swap); n.post_a = v.post_a * k; return n
    return None


def pair(A, B):
    """(C form, R form) if one operand is the calibration and the other a RAM variable"""
    if isinstance(A, Lin) and isinstance(B, Lin):
        if A.kind == 'C' and B.kind == 'R': return A, B
        if B.kind == 'C' and A.kind == 'R': return B, A
    return None
