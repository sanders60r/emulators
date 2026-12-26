"""Static part: the lookup library of a program and every call into it, with the calibration
addresses formed in the straight-line block in front of the call (the record / axis / data pointers)."""
import struct, capstone, functools
LIBPAT = bytes.fromhex('38e3000054a3043e54a8843e54c5043f')   # u8 map value interpolation (P010E500 0x10CE04)
MD = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)


def sx(v): return v - 0x10000 if v & 0x8000 else v


def cal(a):
    """Calibration address (image offset) for a pointer formed by code, or None."""
    if 0x5C0000 <= a < 0x600000: return a - 0x400000
    if 0x1C0000 <= a < 0x200000: return a
    return None


@functools.lru_cache(None)
def library(flash):
    """[(start, end_blr)] of the lookup library functions (contiguous, from the u8 map value
    interpolation to the last curve routine)."""
    a0 = flash.find(LIBPAT)
    out = []; start = a0; last_ok = a0
    for i in MD.disasm(flash[a0:a0 + 0x3800], a0):
        if i.mnemonic == 'blr':
            out.append((start, i.address)); start = i.address + 4
    return out


def libfunc(flash, a):
    for s, e in library(flash):
        if s <= a <= e: return (s, e)
    return None


def words(flash):
    n = 0x1C0000 // 4
    return struct.unpack('>%dI' % n, flash[:n * 4])


@functools.lru_cache(None)
def calls(flash, r2):
    """All bl into the library: {call_pc: dict(target, start, regs{reg: cal addr}, loads[(pc, op, rd, ea_desc)])}.
    The block is followed back from the call to the previous branch / blr / branch target (max 40)."""
    W = words(flash)
    lib = library(flash); lo, hi = lib[0][0], lib[-1][1]
    starts = {s for s, e in lib}
    # branch targets (to cut blocks)
    tgt = set()
    for i, w in enumerate(W):
        op = w >> 26
        if op == 18 and not (w & 2):
            li = w & 0x3FFFFFC
            if li & 0x2000000: li -= 0x4000000
            tgt.add(i * 4 + li)
        elif op == 16 and not (w & 2):
            bd = w & 0xFFFC
            if bd & 0x8000: bd -= 0x10000
            tgt.add(i * 4 + bd)
    out = {}
    for i, w in enumerate(W):
        if w >> 26 != 18 or (w & 3) != 1: continue
        li = w & 0x3FFFFFC
        if li & 0x2000000: li -= 0x4000000
        t = i * 4 + li
        if not (lo <= t <= hi): continue
        c = i * 4
        s = c
        for k in range(1, 61):
            a = c - 4 * k; v = W[a // 4]; op = v >> 26
            if op == 18 or v in (0x4E800020, 0x4E800420) or (op == 16 and (v >> 21) & 0x14 == 0x14): break
            if op == 18 or (op == 18 and v & 1): break
            if (v & 0xFFFF0000) == 0x94210000: break     # stwu r1 prologue
            s = a
        out[c] = dict(target=t, start=s)
    return out


def block_regs(flash, start, end, r2, r13):
    """Simple constant propagation over [start, end): {reg: value} for pointer registers, plus the
    RAM loads [(pc, mnemonic, rd, address)]."""
    R = {2: r2, 13: r13}; loads = []
    for ins in MD.disasm(flash[start:end], start):
        m, ops = ins.mnemonic, ins.op_str.replace(' ', '').split(',')
        def reg(x): return int(x[1:]) if x.startswith('r') else None
        try:
            if m == 'lis': R[reg(ops[0])] = (int(ops[1], 0) << 16) & 0xFFFFFFFF; continue
            if m in ('addi', 'li', 'addis', 'ori', 'la'):
                d = reg(ops[0])
                if m == 'li': R[d] = int(ops[1], 0) & 0xFFFFFFFF; continue
                sreg = reg(ops[1]); imm = int(ops[2], 0)
                if sreg in R:
                    if m == 'addis': R[d] = (R[sreg] + (imm << 16)) & 0xFFFFFFFF
                    elif m == 'ori': R[d] = R[sreg] | imm
                    else: R[d] = (R[sreg] + imm) & 0xFFFFFFFF
                else: R.pop(d, None)
                continue
            if m.startswith('l') and '(' in ins.op_str:
                d = reg(ops[0]); off, base = ops[1].rstrip(')').split('(')
                b = reg(base); ea = (R[b] + int(off, 0)) & 0xFFFFFFFF if b in R else None
                loads.append((ins.address, m, d, ea))
                if m.endswith('u') and b is not None and ea is not None: R[b] = ea
                R.pop(d, None); continue
            if m == 'mr':
                d, sreg = reg(ops[0]), reg(ops[1])
                if sreg in R: R[d] = R[sreg]
                else: R.pop(d, None)
                continue
        except (ValueError, IndexError):
            pass
        if ops and ops[0].startswith('r') and not m.startswith('st') and not m.startswith('cmp'):
            R.pop(reg(ops[0]), None)
    return R, loads
