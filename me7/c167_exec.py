"""Instruction execution for the C167 core (attached to class C167)."""
from c167 import (C167, CPUHalt, F_N, F_C, F_V, F_Z, F_E, F_MULIP, PSW, CSP, SP,
                  MDH, MDL, CP, SYSCON)

FLAGS = F_N | F_C | F_V | F_Z | F_E


def sx8(v):
    return v - 0x100 if v & 0x80 else v


def sx16(v):
    return v - 0x10000 if v & 0x8000 else v


# ------------------------------------------------------------- ALU helpers
def alu(cpu, op, a, b, byte):
    """op: 0 ADD 1 ADDC 2 SUB 3 SUBC 4 CMP 5 XOR 6 AND 7 OR.
    Returns (result, write_back)."""
    mask = 0xFF if byte else 0xFFFF
    sign = 0x80 if byte else 0x8000
    p = cpu.iram[PSW]
    cin = (p >> 1) & 1
    E = F_E if b == sign else 0
    if op in (0, 1):
        c = cin if op == 1 else 0
        r = a + b + c
        res = r & mask
        C = F_C if r > mask else 0
        V = F_V if ((a ^ res) & (b ^ res) & sign) else 0
        Z = F_Z if res == 0 else 0
        if op == 1 and not (p & F_Z):
            Z = 0
        N = F_N if res & sign else 0
        cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | E | Z | V | C | N
        return res, True
    if op in (2, 3, 4):
        c = cin if op == 3 else 0
        r = a - b - c
        res = r & mask
        C = F_C if r < 0 else 0
        V = F_V if ((a ^ b) & (a ^ res) & sign) else 0
        Z = F_Z if res == 0 else 0
        if op == 3 and not (p & F_Z):
            Z = 0
        N = F_N if res & sign else 0
        cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | E | Z | V | C | N
        return res, op != 4
    if op == 5:
        res = a ^ b
    elif op == 6:
        res = a & b
    else:
        res = a | b
    Z = F_Z if res == 0 else 0
    N = F_N if res & sign else 0
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | E | Z | N
    return res, True


def mov_flags(cpu, v, byte):
    sign = 0x80 if byte else 0x8000
    p = cpu.iram[PSW]
    E = F_E if v == sign else 0
    Z = F_Z if v == 0 else 0
    N = F_N if v & sign else 0
    cpu.iram[PSW] = (p & ~(F_E | F_Z | F_N) & 0xFF) | E | Z | N


def bit_flags(cpu, prev):
    # BSET/BCLR/BMOV/JBC/JNBS : E=0 Z=!B V=0 C=0 N=B
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_N if prev else F_Z)


def bit2_flags(cpu, x, y):
    p = cpu.iram[PSW]
    Z = F_Z if not (x or y) else 0
    V = F_V if (x or y) else 0
    C = F_C if (x and y) else 0
    N = F_N if (x ^ y) else 0
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | Z | V | C | N


def read_bit(cpu, boff, pos):
    return (cpu.phys_read16(cpu.bitoff_addr(boff)) >> pos) & 1


def write_bit(cpu, boff, pos, val):
    a = cpu.bitoff_addr(boff)
    w = cpu.phys_read16(a)
    w = (w | (1 << pos)) if val else (w & ~(1 << pos))
    cpu.phys_write16(a, w)


def shift(cpu, kind, n, cnt):
    """kind: 0 ROL 1 ROR 2 SHL 3 SHR 4 ASHR"""
    v = cpu.R(n)
    cnt &= 0xF
    C = 0
    V = 0
    for _ in range(cnt):
        if kind == 0:
            C = v >> 15
            v = ((v << 1) | C) & 0xFFFF
        elif kind == 1:
            V |= C
            C = v & 1
            v = (v >> 1) | (C << 15)
        elif kind == 2:
            C = v >> 15
            v = (v << 1) & 0xFFFF
        elif kind == 3:
            V |= C
            C = v & 1
            v >>= 1
        else:
            V |= C
            C = v & 1
            v = (v >> 1) | (v & 0x8000)
    cpu.setR(n, v)
    p = cpu.iram[PSW]
    f = (F_Z if v == 0 else 0) | (F_N if v & 0x8000 else 0) | (F_C if C else 0)
    if kind in (1, 3, 4):
        f |= F_V if V else 0
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | f


def step(cpu):
    pc = cpu.ip
    csp = cpu.iram[CSP]
    base = csp << 16
    ph = base | pc
    op = cpu.phys_read8(ph)
    b1 = cpu.phys_read8(ph + 1)
    if cpu.trace:
        cpu.trace(cpu, ph, op)
    cpu.ext_loaded = False
    cpu.icount += 1
    size = INSN_SIZE[op]
    if size == 4:
        w2 = cpu.phys_read16(base | ((pc + 2) & 0xFFFF))
    else:
        w2 = 0
    cpu.ip = (pc + size) & 0xFFFF
    HANDLERS[op](cpu, op, b1, w2)
    # extend-sequence counter: counts instructions after the EXT* itself
    if not cpu.ext_loaded and cpu.ext_count:
        cpu.ext_count -= 1
        if cpu.ext_count == 0:
            cpu.ext_kind = 0
            cpu.ext_esfr = False


C167.step = step

INSN_SIZE = [2] * 256
for o in (0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0A, 0x1A, 0x2A, 0x3A, 0x4A, 0x5A, 0x6A, 0x7A):
    INSN_SIZE[o] = 4
for hi in range(0, 0x80, 0x10):
    for lo in (0x2, 0x3, 0x4, 0x5, 0x6, 0x7):
        INSN_SIZE[hi | lo] = 4
for o in (0x82, 0x84, 0x86, 0x87, 0x8A, 0x92, 0x94, 0x96, 0x97, 0x9A,
          0xA2, 0xA4, 0xA5, 0xA6, 0xA7, 0xAA, 0xB2, 0xB4, 0xB5, 0xB6, 0xB7, 0xBA,
          0xC2, 0xC4, 0xC5, 0xC6, 0xCA, 0xD2, 0xD4, 0xD5, 0xD6, 0xD7, 0xDA,
          0xE2, 0xE4, 0xE6, 0xE7, 0xEA, 0xF2, 0xF3, 0xF4, 0xF6, 0xF7, 0xFA):
    INSN_SIZE[o] = 4
# 0x44/0x45 are undefined (but in the 4-byte column): treat as 2
INSN_SIZE[0x44] = 2
INSN_SIZE[0x45] = 2


def undef(cpu, op, b1, w2):
    raise CPUHalt("undefined opcode %02X at %06X" % (op, cpu.code_phys() - 2))


HANDLERS = [undef] * 256


def h(*ops):
    def deco(f):
        for o in ops:
            HANDLERS[o] = f
        return f
    return deco


# ---------------------------------------------- ALU group 0x00..0x7F
def alu_group(cpu, op, b1, w2):
    kind = op >> 4           # 0 ADD 1 ADDC 2 SUB 3 SUBC 4 CMP 5 XOR 6 AND 7 OR
    if kind == 4:
        aop = 4
    elif kind < 4:
        aop = kind
    else:
        aop = kind  # 5 XOR 6 AND 7 OR
    byte = op & 1
    mode = op & 0xF
    if mode in (0, 1):                     # Rn, Rm
        n, m = b1 >> 4, b1 & 0xF
        if byte:
            r, wb = alu(cpu, aop, cpu.Rb(n), cpu.Rb(m), 1)
            if wb: cpu.setRb(n, r)
        else:
            r, wb = alu(cpu, aop, cpu.R(n), cpu.R(m), 0)
            if wb: cpu.setR(n, r)
    elif mode in (2, 3):                   # reg, mem
        rr = b1
        a = w2
        if byte:
            r, wb = alu(cpu, aop, cpu.reg_r8(rr), cpu.mem_r8(a), 1)
            if wb: cpu.reg_w8(rr, r)
        else:
            r, wb = alu(cpu, aop, cpu.reg_r16(rr), cpu.mem_r16(a), 0)
            if wb: cpu.reg_w16(rr, r)
    elif mode in (4, 5):                   # mem, reg
        rr = b1
        a = w2
        if byte:
            r, wb = alu(cpu, aop, cpu.mem_r8(a), cpu.reg_r8(rr), 1)
            if wb: cpu.mem_w8(a, r)
        else:
            r, wb = alu(cpu, aop, cpu.mem_r16(a), cpu.reg_r16(rr), 0)
            if wb: cpu.mem_w16(a, r)
    elif mode in (6, 7):                   # reg, #data
        rr = b1
        if byte:
            r, wb = alu(cpu, aop, cpu.reg_r8(rr), w2 & 0xFF, 1)
            if wb: cpu.reg_w8(rr, r)
        else:
            r, wb = alu(cpu, aop, cpu.reg_r16(rr), w2, 0)
            if wb: cpu.reg_w16(rr, r)
    else:                                   # 8/9: Rn, [Ri] / [Ri+] / #data3
        n = b1 >> 4
        lo = b1 & 0xF
        if lo & 8:
            i = lo & 3
            ptr = cpu.R(i)
            if byte:
                src = cpu.mem_r8(ptr)
            else:
                src = cpu.mem_r16(ptr)
            if lo & 4:
                cpu.setR(i, (ptr + (1 if byte else 2)) & 0xFFFF)
        else:
            src = lo & 7
        if byte:
            r, wb = alu(cpu, aop, cpu.Rb(n), src, 1)
            if wb: cpu.setRb(n, r)
        else:
            r, wb = alu(cpu, aop, cpu.R(n), src, 0)
            if wb: cpu.setR(n, r)


for hi in range(0, 0x80, 0x10):
    for lo in range(0, 10):
        if hi == 0x40 and lo in (4, 5):
            continue
        HANDLERS[hi | lo] = alu_group


# ---------------------------------------------- BCLR / BSET  (qE / qF)
@h(*[(q << 4) | 0xE for q in range(16)])
def bclr(cpu, op, b1, w2):
    q = op >> 4
    prev = read_bit(cpu, b1, q)
    write_bit(cpu, b1, q, 0)
    bit_flags(cpu, prev)


@h(*[(q << 4) | 0xF for q in range(16)])
def bset(cpu, op, b1, w2):
    q = op >> 4
    prev = read_bit(cpu, b1, q)
    write_bit(cpu, b1, q, 1)
    bit_flags(cpu, prev)


# ---------------------------------------------- JMPR cc  (cD)
@h(*[(c << 4) | 0xD for c in range(16)])
def jmpr(cpu, op, b1, w2):
    if cpu.cond(op >> 4):
        cpu.ip = (cpu.ip + 2 * sx8(b1)) & 0xFFFF


# ---------------------------------------------- bit field / 2-bit ops
@h(0x0A)
def bfldl(cpu, op, b1, w2):
    mask = w2 & 0xFF
    data = w2 >> 8
    a = cpu.bitoff_addr(b1)
    v = cpu.phys_read16(a)
    lo = ((v & 0xFF) & ~mask & 0xFF) | data
    v = (v & 0xFF00) | (lo & 0xFF)
    cpu.phys_write16(a, v)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_Z if v == 0 else 0) | (F_N if v & 0x8000 else 0)


@h(0x1A)
def bfldh(cpu, op, b1, w2):
    data = w2 & 0xFF
    mask = w2 >> 8
    a = cpu.bitoff_addr(b1)
    v = cpu.phys_read16(a)
    hi = (((v >> 8) & ~mask) & 0xFF) | data
    v = (v & 0x00FF) | ((hi & 0xFF) << 8)
    cpu.phys_write16(a, v)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_Z if v == 0 else 0) | (F_N if v & 0x8000 else 0)


@h(0x2A, 0x3A, 0x4A, 0x5A, 0x6A, 0x7A)
def bitop2(cpu, op, b1, w2):
    QQ = b1
    ZZ = w2 & 0xFF
    qz = w2 >> 8
    q = qz >> 4
    z = qz & 0xF
    src = read_bit(cpu, QQ, q)
    dst = read_bit(cpu, ZZ, z)
    if op == 0x2A:            # BCMP op1=Z.z op2=Q.q
        bit2_flags(cpu, dst, src)
    elif op == 0x3A:          # BMOVN
        write_bit(cpu, ZZ, z, src ^ 1)
        bit_flags(cpu, src)
    elif op == 0x4A:          # BMOV
        write_bit(cpu, ZZ, z, src)
        bit_flags(cpu, src)
    elif op == 0x5A:          # BOR
        bit2_flags(cpu, dst, src)
        write_bit(cpu, ZZ, z, dst | src)
    elif op == 0x6A:          # BAND
        bit2_flags(cpu, dst, src)
        write_bit(cpu, ZZ, z, dst & src)
    else:                     # BXOR
        bit2_flags(cpu, dst, src)
        write_bit(cpu, ZZ, z, dst ^ src)


# ---------------------------------------------- MUL / DIV / PRIOR
@h(0x0B, 0x1B)
def mul(cpu, op, b1, w2):
    a, b = cpu.R(b1 >> 4), cpu.R(b1 & 0xF)
    if op == 0x0B:
        r = sx16(a) * sx16(b)
        V = F_V if not (-0x8000 <= r <= 0x7FFF) else 0
    else:
        r = a * b
        V = F_V if r > 0xFFFF else 0
    r &= 0xFFFFFFFF
    cpu._w16i(MDH, r >> 16)
    cpu._w16i(MDL, r & 0xFFFF)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | V | (F_Z if r == 0 else 0) | (F_N if r & 0x80000000 else 0)


def _div(cpu, n, kind):
    d = cpu.R(n)
    md = (cpu._r16i(MDH) << 16) | cpu._r16i(MDL)
    mdl = cpu._r16i(MDL)
    V = 0
    q = rem = 0
    if d == 0:
        V = F_V
    elif kind == 0:          # DIV signed 16/16
        a, b = sx16(mdl), sx16(d)
        q = int(a / b)
        rem = a - q * b
        if not (-0x8000 <= q <= 0x7FFF):
            V = F_V
    elif kind == 1:          # DIVU
        q, rem = divmod(mdl, d)
    elif kind == 2:          # DIVL signed 32/16
        a = md - (1 << 32) if md & 0x80000000 else md
        b = sx16(d)
        q = int(a / b)
        rem = a - q * b
        if not (-0x8000 <= q <= 0x7FFF):
            V = F_V
    else:                    # DIVLU
        q, rem = divmod(md, d)
        if q > 0xFFFF:
            V = F_V
    q &= 0xFFFF
    rem &= 0xFFFF
    if not V or d != 0:
        cpu._w16i(MDL, q)
        cpu._w16i(MDH, rem)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | V | (F_Z if q == 0 else 0) | (F_N if q & 0x8000 else 0)


@h(0x4B)
def div(cpu, op, b1, w2): _div(cpu, b1 & 0xF, 0)


@h(0x5B)
def divu(cpu, op, b1, w2): _div(cpu, b1 & 0xF, 1)


@h(0x6B)
def divl(cpu, op, b1, w2): _div(cpu, b1 & 0xF, 2)


@h(0x7B)
def divlu(cpu, op, b1, w2): _div(cpu, b1 & 0xF, 3)


@h(0x2B)
def prior(cpu, op, b1, w2):
    v = cpu.R(b1 & 0xF)
    src0 = v
    cnt = 0
    if v:
        while not (v & 0x8000) and cnt < 15:
            v = (v << 1) & 0xFFFF
            cnt += 1
    cpu.setR(b1 >> 4, cnt)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_Z if src0 == 0 else 0)


# ---------------------------------------------- shifts
@h(0x0C)
def rol_r(cpu, op, b1, w2): shift(cpu, 0, b1 >> 4, cpu.R(b1 & 0xF))


@h(0x1C)
def rol_i(cpu, op, b1, w2): shift(cpu, 0, b1 & 0xF, b1 >> 4)


@h(0x2C)
def ror_r(cpu, op, b1, w2): shift(cpu, 1, b1 >> 4, cpu.R(b1 & 0xF))


@h(0x3C)
def ror_i(cpu, op, b1, w2): shift(cpu, 1, b1 & 0xF, b1 >> 4)


@h(0x4C)
def shl_r(cpu, op, b1, w2): shift(cpu, 2, b1 >> 4, cpu.R(b1 & 0xF))


@h(0x5C)
def shl_i(cpu, op, b1, w2): shift(cpu, 2, b1 & 0xF, b1 >> 4)


@h(0x6C)
def shr_r(cpu, op, b1, w2): shift(cpu, 3, b1 >> 4, cpu.R(b1 & 0xF))


@h(0x7C)
def shr_i(cpu, op, b1, w2): shift(cpu, 3, b1 & 0xF, b1 >> 4)


@h(0xAC)
def ashr_r(cpu, op, b1, w2): shift(cpu, 4, b1 >> 4, cpu.R(b1 & 0xF))


@h(0xBC)
def ashr_i(cpu, op, b1, w2): shift(cpu, 4, b1 & 0xF, b1 >> 4)


# ---------------------------------------------- CMPI / CMPD
def cmp_step(cpu, n, b, delta):
    a = cpu.R(n)
    alu(cpu, 4, a, b & 0xFFFF, 0)
    cpu.setR(n, (a + delta) & 0xFFFF)


@h(0x80)
def cmpi1_i(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, b1 >> 4, 1)


@h(0x90)
def cmpi2_i(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, b1 >> 4, 2)


@h(0xA0)
def cmpd1_i(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, b1 >> 4, -1)


@h(0xB0)
def cmpd2_i(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, b1 >> 4, -2)


@h(0x86)
def cmpi1_d(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, w2, 1)


@h(0x96)
def cmpi2_d(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, w2, 2)


@h(0xA6)
def cmpd1_d(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, w2, -1)


@h(0xB6)
def cmpd2_d(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, w2, -2)


@h(0x82)
def cmpi1_m(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, cpu.mem_r16(w2), 1)


@h(0x92)
def cmpi2_m(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, cpu.mem_r16(w2), 2)


@h(0xA2)
def cmpd1_m(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, cpu.mem_r16(w2), -1)


@h(0xB2)
def cmpd2_m(cpu, op, b1, w2): cmp_step(cpu, b1 & 0xF, cpu.mem_r16(w2), -2)


# ---------------------------------------------- NEG / CPL
@h(0x81)
def neg(cpu, op, b1, w2):
    n = b1 >> 4
    r, _ = alu(cpu, 2, 0, cpu.R(n), 0)
    cpu.setR(n, r)


@h(0xA1)
def negb(cpu, op, b1, w2):
    n = b1 >> 4
    r, _ = alu(cpu, 2, 0, cpu.Rb(n), 1)
    cpu.setRb(n, r)


@h(0x91)
def cpl(cpu, op, b1, w2):
    n = b1 >> 4
    v = cpu.R(n)
    r = (~v) & 0xFFFF
    cpu.setR(n, r)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_E if v == 0x8000 else 0) | (F_Z if r == 0 else 0) | (F_N if r & 0x8000 else 0)


@h(0xB1)
def cplb(cpu, op, b1, w2):
    n = b1 >> 4
    v = cpu.Rb(n)
    r = (~v) & 0xFF
    cpu.setRb(n, r)
    p = cpu.iram[PSW]
    cpu.iram[PSW] = (p & ~FLAGS & 0xFF) | (F_E if v == 0x80 else 0) | (F_Z if r == 0 else 0) | (F_N if r & 0x80 else 0)


# ---------------------------------------------- MOV family
@h(0xF0)
def mov_rr(cpu, op, b1, w2):
    v = cpu.R(b1 & 0xF); mov_flags(cpu, v, 0); cpu.setR(b1 >> 4, v)


@h(0xF1)
def movb_rr(cpu, op, b1, w2):
    v = cpu.Rb(b1 & 0xF); mov_flags(cpu, v, 1); cpu.setRb(b1 >> 4, v)


@h(0xE0)
def mov_r4(cpu, op, b1, w2):
    v = b1 >> 4; mov_flags(cpu, v, 0); cpu.setR(b1 & 0xF, v)


@h(0xE1)
def movb_r4(cpu, op, b1, w2):
    v = b1 >> 4; mov_flags(cpu, v, 1); cpu.setRb(b1 & 0xF, v)


@h(0xE6)
def mov_regi(cpu, op, b1, w2):
    mov_flags(cpu, w2, 0); cpu.reg_w16(b1, w2)


@h(0xE7)
def movb_regi(cpu, op, b1, w2):
    v = w2 & 0xFF; mov_flags(cpu, v, 1); cpu.reg_w8(b1, v)


@h(0xA8)
def mov_r_ind(cpu, op, b1, w2):
    v = cpu.mem_r16(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 0); cpu.setR(b1 >> 4, v)


@h(0xA9)
def movb_r_ind(cpu, op, b1, w2):
    v = cpu.mem_r8(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 1); cpu.setRb(b1 >> 4, v)


@h(0x98)
def mov_r_indp(cpu, op, b1, w2):
    m = b1 & 0xF; p = cpu.R(m)
    v = cpu.mem_r16(p); cpu.setR(m, (p + 2) & 0xFFFF)
    mov_flags(cpu, v, 0); cpu.setR(b1 >> 4, v)


@h(0x99)
def movb_r_indp(cpu, op, b1, w2):
    m = b1 & 0xF; p = cpu.R(m)
    v = cpu.mem_r8(p); cpu.setR(m, (p + 1) & 0xFFFF)
    mov_flags(cpu, v, 1); cpu.setRb(b1 >> 4, v)


@h(0xB8)
def mov_ind_r(cpu, op, b1, w2):
    v = cpu.R(b1 >> 4); mov_flags(cpu, v, 0); cpu.mem_w16(cpu.R(b1 & 0xF), v)


@h(0xB9)
def movb_ind_r(cpu, op, b1, w2):
    v = cpu.Rb(b1 >> 4); mov_flags(cpu, v, 1); cpu.mem_w8(cpu.R(b1 & 0xF), v)


@h(0x88)
def mov_mind_r(cpu, op, b1, w2):
    m = b1 & 0xF
    p = (cpu.R(m) - 2) & 0xFFFF
    cpu.setR(m, p)
    v = cpu.R(b1 >> 4); mov_flags(cpu, v, 0); cpu.mem_w16(p, v)


@h(0x89)
def movb_mind_r(cpu, op, b1, w2):
    m = b1 & 0xF
    p = (cpu.R(m) - 1) & 0xFFFF
    cpu.setR(m, p)
    v = cpu.Rb(b1 >> 4); mov_flags(cpu, v, 1); cpu.mem_w8(p, v)


@h(0xC8)
def mov_ii(cpu, op, b1, w2):
    v = cpu.mem_r16(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 0); cpu.mem_w16(cpu.R(b1 >> 4), v)


@h(0xC9)
def movb_ii(cpu, op, b1, w2):
    v = cpu.mem_r8(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 1); cpu.mem_w8(cpu.R(b1 >> 4), v)


@h(0xD8)
def mov_ipi(cpu, op, b1, w2):
    n = b1 >> 4
    v = cpu.mem_r16(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 0)
    p = cpu.R(n); cpu.mem_w16(p, v); cpu.setR(n, (p + 2) & 0xFFFF)


@h(0xD9)
def movb_ipi(cpu, op, b1, w2):
    n = b1 >> 4
    v = cpu.mem_r8(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 1)
    p = cpu.R(n); cpu.mem_w8(p, v); cpu.setR(n, (p + 1) & 0xFFFF)


@h(0xE8)
def mov_iip(cpu, op, b1, w2):
    m = b1 & 0xF
    p = cpu.R(m)
    v = cpu.mem_r16(p); cpu.setR(m, (p + 2) & 0xFFFF); mov_flags(cpu, v, 0)
    cpu.mem_w16(cpu.R(b1 >> 4), v)


@h(0xE9)
def movb_iip(cpu, op, b1, w2):
    m = b1 & 0xF
    p = cpu.R(m)
    v = cpu.mem_r8(p); cpu.setR(m, (p + 1) & 0xFFFF); mov_flags(cpu, v, 1)
    cpu.mem_w8(cpu.R(b1 >> 4), v)


@h(0xD4)
def mov_r_idx(cpu, op, b1, w2):
    v = cpu.mem_r16((cpu.R(b1 & 0xF) + w2) & 0xFFFF); mov_flags(cpu, v, 0); cpu.setR(b1 >> 4, v)


@h(0xF4)
def movb_r_idx(cpu, op, b1, w2):
    v = cpu.mem_r8((cpu.R(b1 & 0xF) + w2) & 0xFFFF); mov_flags(cpu, v, 1); cpu.setRb(b1 >> 4, v)


@h(0xC4)
def mov_idx_r(cpu, op, b1, w2):
    v = cpu.R(b1 >> 4); mov_flags(cpu, v, 0); cpu.mem_w16((cpu.R(b1 & 0xF) + w2) & 0xFFFF, v)


@h(0xE4)
def movb_idx_r(cpu, op, b1, w2):
    v = cpu.Rb(b1 >> 4); mov_flags(cpu, v, 1); cpu.mem_w8((cpu.R(b1 & 0xF) + w2) & 0xFFFF, v)


@h(0x84)
def mov_ind_mem(cpu, op, b1, w2):
    v = cpu.mem_r16(w2); mov_flags(cpu, v, 0); cpu.mem_w16(cpu.R(b1 & 0xF), v)


@h(0xA4)
def movb_ind_mem(cpu, op, b1, w2):
    v = cpu.mem_r8(w2); mov_flags(cpu, v, 1); cpu.mem_w8(cpu.R(b1 & 0xF), v)


@h(0x94)
def mov_mem_ind(cpu, op, b1, w2):
    v = cpu.mem_r16(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 0); cpu.mem_w16(w2, v)


@h(0xB4)
def movb_mem_ind(cpu, op, b1, w2):
    v = cpu.mem_r8(cpu.R(b1 & 0xF)); mov_flags(cpu, v, 1); cpu.mem_w8(w2, v)


@h(0xF2)
def mov_reg_mem(cpu, op, b1, w2):
    v = cpu.mem_r16(w2); mov_flags(cpu, v, 0); cpu.reg_w16(b1, v)


@h(0xF3)
def movb_reg_mem(cpu, op, b1, w2):
    v = cpu.mem_r8(w2); mov_flags(cpu, v, 1); cpu.reg_w8(b1, v)


@h(0xF6)
def mov_mem_reg(cpu, op, b1, w2):
    v = cpu.reg_r16(b1); mov_flags(cpu, v, 0); cpu.mem_w16(w2, v)


@h(0xF7)
def movb_mem_reg(cpu, op, b1, w2):
    v = cpu.reg_r8(b1); mov_flags(cpu, v, 1); cpu.mem_w8(w2, v)


def ext_flags(cpu, src8, signed):
    p = cpu.iram[PSW]
    f = F_Z if src8 == 0 else 0
    if signed and src8 & 0x80:
        f |= F_N
    cpu.iram[PSW] = (p & ~(F_E | F_Z | F_N) & 0xFF) | f


@h(0xC0)
def movbz_rr(cpu, op, b1, w2):
    v = cpu.Rb(b1 >> 4); ext_flags(cpu, v, 0); cpu.setR(b1 & 0xF, v)


@h(0xD0)
def movbs_rr(cpu, op, b1, w2):
    v = cpu.Rb(b1 >> 4); ext_flags(cpu, v, 1); cpu.setR(b1 & 0xF, v | (0xFF00 if v & 0x80 else 0))


@h(0xC2)
def movbz_reg_mem(cpu, op, b1, w2):
    v = cpu.mem_r8(w2); ext_flags(cpu, v, 0); cpu.reg_w16(b1, v)


@h(0xD2)
def movbs_reg_mem(cpu, op, b1, w2):
    v = cpu.mem_r8(w2); ext_flags(cpu, v, 1); cpu.reg_w16(b1, v | (0xFF00 if v & 0x80 else 0))


@h(0xC5)
def movbz_mem_reg(cpu, op, b1, w2):
    v = cpu.reg_r8(b1); ext_flags(cpu, v, 0); cpu.mem_w16(w2, v)


@h(0xD5)
def movbs_mem_reg(cpu, op, b1, w2):
    v = cpu.reg_r8(b1); ext_flags(cpu, v, 1); cpu.mem_w16(w2, v | (0xFF00 if v & 0x80 else 0))


# ---------------------------------------------- jumps / calls
@h(0xEA)
def jmpa(cpu, op, b1, w2):
    if cpu.cond(b1 >> 4):
        cpu.ip = w2


@h(0x9C)
def jmpi(cpu, op, b1, w2):
    if cpu.cond(b1 >> 4):
        cpu.ip = cpu.R(b1 & 0xF)


@h(0xFA)
def jmps(cpu, op, b1, w2):
    cpu._w16i(CSP, b1)
    cpu.ip = w2


@h(0xCA)
def calla(cpu, op, b1, w2):
    if cpu.cond(b1 >> 4):
        cpu.push(cpu.ip)
        cpu.ip = w2


@h(0xAB)
def calli(cpu, op, b1, w2):
    if cpu.cond(b1 >> 4):
        t = cpu.R(b1 & 0xF)
        cpu.push(cpu.ip)
        cpu.ip = t


@h(0xBB)
def callr(cpu, op, b1, w2):
    cpu.push(cpu.ip)
    cpu.ip = (cpu.ip + 2 * sx8(b1)) & 0xFFFF


@h(0xDA)
def calls(cpu, op, b1, w2):
    cpu.push(cpu._r16i(CSP))
    cpu.push(cpu.ip)
    cpu._w16i(CSP, b1)
    cpu.ip = w2


@h(0xE2)
def pcall(cpu, op, b1, w2):
    v = cpu.reg_r16(b1)
    mov_flags(cpu, v, 0)
    cpu.push(v)
    cpu.push(cpu.ip)
    cpu.ip = w2


@h(0x8A, 0x9A, 0xAA, 0xBA)
def jbit(cpu, op, b1, w2):
    rel = w2 & 0xFF
    q = w2 >> 12
    bit = read_bit(cpu, b1, q)
    if op == 0x8A:
        take = bit
    elif op == 0x9A:
        take = not bit
    elif op == 0xAA:
        take = bit
        bit_flags(cpu, bit)
        if bit:
            write_bit(cpu, b1, q, 0)
    else:
        take = not bit
        bit_flags(cpu, bit)
        if not bit:
            write_bit(cpu, b1, q, 1)
    if take:
        cpu.ip = (cpu.ip + 2 * sx8(rel)) & 0xFFFF


@h(0x9B)
def trap(cpu, op, b1, w2):
    cpu.raise_trap((b1 >> 1) & 0x7F)


@h(0xCB)
def ret(cpu, op, b1, w2):
    cpu.ip = cpu.pop()


@h(0xDB)
def rets(cpu, op, b1, w2):
    cpu.ip = cpu.pop()
    cpu._w16i(CSP, cpu.pop() & 0xFF)


@h(0xEB)
def retp(cpu, op, b1, w2):
    cpu.ip = cpu.pop()
    v = cpu.pop()
    mov_flags(cpu, v, 0)
    cpu.reg_w16(b1, v)


@h(0xFB)
def reti(cpu, op, b1, w2):
    cpu.ip = cpu.pop()
    if cpu.seg_enabled():
        cpu._w16i(CSP, cpu.pop() & 0xFF)
    cpu.set_psw(cpu.pop())


# ---------------------------------------------- stack
@h(0xEC)
def push(cpu, op, b1, w2):
    v = cpu.reg_r16(b1); mov_flags(cpu, v, 0); cpu.push(v)


@h(0xFC)
def pop(cpu, op, b1, w2):
    v = cpu.pop(); mov_flags(cpu, v, 0); cpu.reg_w16(b1, v)


@h(0xC6)
def scxt_i(cpu, op, b1, w2):
    cpu.push(cpu.reg_r16(b1)); cpu.reg_w16(b1, w2)


@h(0xD6)
def scxt_m(cpu, op, b1, w2):
    v = cpu.mem_r16(w2)
    cpu.push(cpu.reg_r16(b1)); cpu.reg_w16(b1, v)


# ---------------------------------------------- system / ext
@h(0xCC)
def nop(cpu, op, b1, w2):
    pass


@h(0xA5, 0xB5, 0xA7, 0xB7, 0x87, 0x97)
def sysctl(cpu, op, b1, w2):
    if op == 0xA7:
        if cpu.periph: cpu.periph.srvwdt()
    elif op == 0xA5:
        if cpu.periph: cpu.periph.diswdt()
    elif op == 0xB5:
        cpu.einit_done = True
    elif op == 0xB7:
        if getattr(cpu, 'ignore_srst', False):
            cpu.srst_log.append((cpu.icount, cpu.code_phys() - 4, cpu.R(4), cpu.R(12)))
        else:
            raise CPUHalt("SRST at %06X" % (cpu.code_phys() - 4))
    elif op == 0x87:
        if cpu.periph: cpu.periph.idle()
    else:
        raise CPUHalt("PWRDN")


@h(0xD1)
def atomic_extr(cpu, op, b1, w2):
    cpu.ext_loaded = True
    n = ((b1 >> 4) & 3) + 1
    cpu.ext_count = n
    cpu.ext_kind = 0
    cpu.ext_esfr = bool(b1 & 0x80)


@h(0xDC)
def ext_rw(cpu, op, b1, w2):
    cpu.ext_loaded = True
    n = ((b1 >> 4) & 3) + 1
    sub = b1 >> 6
    val = cpu.R(b1 & 0xF)
    cpu.ext_count = n
    cpu.ext_kind = 2 if sub in (0, 2) else 1
    cpu.ext_val = val
    cpu.ext_esfr = sub >= 2


@h(0xD7)
def ext_imm(cpu, op, b1, w2):
    cpu.ext_loaded = True
    n = ((b1 >> 4) & 3) + 1
    sub = b1 >> 6
    cpu.ext_count = n
    if sub in (0, 2):
        cpu.ext_kind = 2
        cpu.ext_val = w2 & 0xFF
    else:
        cpu.ext_kind = 1
        cpu.ext_val = w2 & 0x3FF
    cpu.ext_esfr = sub >= 2
