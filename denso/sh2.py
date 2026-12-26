"""SH-2E reference core (Renesas SH7058, Denso engine ECUs): a plain, readable interpreter.

Integer set of the SH-2 plus the SH-2E single-precision FPU. Big-endian. Delayed branches
run their slot before the jump. The C core (sh2core.c, later) must match this one instruction
for instruction (lockstep.py).

    cpu = SH2(bus)       bus: rd8/rd16/rd32/wr8/wr16/wr32(addr[, value])
    cpu.reset()          PC and R15 from the vector table at 0 (power-on reset)
    cpu.step()           one instruction (a delayed branch and its slot count as two)

Checked against the SH-2E software manual (REJ09B0316): FPU results, flags and the FPU
exception (section 7.3 operation code), MAC.W / MAC.L with S = 1 (MACW() / MACL()), and the PC
a PC-relative load sees in a delay slot (branch destination + 2). Where the manual's text and
its operation code differ (MAC.W, S = 1: MACH bit 0 on overflow) the code is followed.
"""
import struct
from fractions import Fraction

M32 = 0xFFFFFFFF


def s8(v): return v - 0x100 if v & 0x80 else v
def s12(v): return v - 0x1000 if v & 0x800 else v
def s16(v): return v - 0x10000 if v & 0x8000 else v
def s32(v): return v - 0x100000000 if v & 0x80000000 else v


# ------------------------------------------------------------------ single precision, SH-2E
# Round to zero, denormals as zero (inputs and results), as the SH-2E FPU always does.
def f_from(bits):
    """float32 bits -> exact value (Fraction), 'nan', '+inf', '-inf'; denormal -> 0"""
    e = (bits >> 23) & 0xFF; m = bits & 0x7FFFFF; neg = bits >> 31
    if e == 0xFF: return 'nan' if m else ('-inf' if neg else '+inf')
    if e == 0: return Fraction(0) if not neg else Fraction(0)   # +-0 and denormals
    v = Fraction(m | 0x800000) * Fraction(2) ** (e - 150)
    return -v if neg else v


def f_neg0(bits): return (bits >> 23) & 0xFF == 0 and bits >> 31


def f_to(v, neg_zero=False):
    """exact value -> float32 bits, rounded toward zero; tiny -> 0; huge -> largest finite"""
    if v == 0: return 0x80000000 if neg_zero else 0
    neg = v < 0; a = -v if neg else v
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if Fraction(2) ** e > a: e -= 1
    while Fraction(2) ** (e + 1) <= a: e += 1
    be = e + 127
    if be <= 0: return 0x80000000 if neg else 0           # would be denormal: flushed
    if be >= 0xFF: return (0xFF7FFFFF if neg else 0x7F7FFFFF)   # RZ overflow: largest finite
    m = int(a / Fraction(2) ** (e - 23))                  # truncates toward zero
    return (neg << 31) | (be << 23) | (m & 0x7FFFFF)


QNAN = 0x7FBFFFFF   # qnan() in the SH-2E software manual


class SH2:
    def __init__(self, bus):
        self.bus = bus
        self.r = [0] * 16
        self.f = [0] * 16          # FR0-FR15 as float32 bits
        self.sr = 0x000000F0; self.gbr = 0; self.vbr = 0
        self.mach = 0; self.macl = 0; self.pr = 0; self.pc = 0
        self.fpul = 0; self.fpscr = 0x00040001
        self.icount = 0
        self.slot = None           # branch target while a delay slot runs
        self.slot_pc = None        # address of the delayed branch whose slot is running
        self.halted = False        # SLEEP
        self.slot_pcrel = 0         # PC-relative loads seen in delay slots
        self.exc = None            # pending exception vector (illegal instruction ...)
        self.tab = build_table()

    # SR bits
    T = 1; S = 2; Q = 0x100; Mb = 0x200

    def t(self): return self.sr & 1
    def set_t(self, c): self.sr = (self.sr & ~1) | (1 if c else 0)

    def reset(self):
        self.pc = self.bus.rd32(0); self.r[15] = self.bus.rd32(4)
        self.vbr = 0; self.sr = 0x000000F0; self.slot = None

    # ---------------------------------------------------------------- exceptions
    def exception(self, vec, ret_pc, imask=None):
        """Push SR, then the return PC; PC from VBR + 4 * vec."""
        self.r[15] = (self.r[15] - 4) & M32; self.bus.wr32(self.r[15], self.sr)
        self.r[15] = (self.r[15] - 4) & M32; self.bus.wr32(self.r[15], ret_pc)
        if imask is not None: self.sr = (self.sr & ~0xF0) | (imask << 4)
        self.pc = self.bus.rd32((self.vbr + 4 * vec) & M32); self.slot = None; self.halted = False

    def interrupt(self, vec, level):
        """Accept an interrupt if level > SR.I3-0 (not between a branch and its slot)."""
        if self.slot is not None or level <= (self.sr >> 4) & 0xF: return False
        self.exception(vec, self.pc, level); return True

    # ---------------------------------------------------------------- run
    def step(self):
        if self.halted: self.icount += 1; return
        pc = self.pc
        op = self.bus.rd16(pc)
        h = self.tab[op]
        in_slot = self.slot is not None
        target = self.slot
        if in_slot and h[2]:                       # branch in a delay slot: slot illegal
            self.slot = None; self.exception(6, self.slot_pc); self.icount += 1; return
        self.pc = (pc + 2) & M32
        if h[0] is None:
            self.slot = None
            self.exception(6 if in_slot else 4, self.slot_pc if in_slot else pc); self.icount += 1; return
        h[0](self, op, pc)
        self.icount += 1
        if in_slot:
            self.slot = None; self.pc = target

    def delayed(self, pc, target):
        self.slot = target & M32; self.slot_pc = pc

    def pcrel_base(self, pc):
        """PC as a PC-relative load sees it: the instruction's address + 4; in a delay slot,
        the branch destination + 2 (SH-2E software manual, MOV @(disp,PC) and MOVA notes)."""
        if self.slot is not None:
            self.slot_pcrel += 1
            return (self.slot + 2) & M32
        return (pc + 4) & M32

    def run(self, n):
        for _ in range(n): self.step()


# ==================================================================== instruction handlers
def N(op): return (op >> 8) & 0xF
def Mr(op): return (op >> 4) & 0xF


def _mov_rr(c, op, pc): c.r[N(op)] = c.r[Mr(op)]
def _mov_i(c, op, pc): c.r[N(op)] = s8(op & 0xFF) & M32
def _movw_pc(c, op, pc): c.r[N(op)] = s16(c.bus.rd16((c.pcrel_base(pc) + (op & 0xFF) * 2) & M32)) & M32
def _movl_pc(c, op, pc): c.r[N(op)] = c.bus.rd32(((c.pcrel_base(pc) & ~3) + (op & 0xFF) * 4) & M32)
def _mova(c, op, pc): c.r[0] = ((c.pcrel_base(pc) & ~3) + (op & 0xFF) * 4) & M32


def _ld(size, signed=True):
    rd = {1: 'rd8', 2: 'rd16', 4: 'rd32'}[size]
    def ext(v):
        if size == 1: return s8(v) & M32
        if size == 2: return s16(v) & M32
        return v
    return rd, ext


def mk_load(size, mode):
    rdn, ext = _ld(size)
    if mode == '@Rm':
        def f(c, op, pc): c.r[N(op)] = ext(getattr(c.bus, rdn)(c.r[Mr(op)]))
    elif mode == '@Rm+':
        def f(c, op, pc):
            n, m = N(op), Mr(op); v = ext(getattr(c.bus, rdn)(c.r[m]))
            if n != m: c.r[m] = (c.r[m] + size) & M32
            c.r[n] = v
    elif mode == '@(R0,Rm)':
        def f(c, op, pc): c.r[N(op)] = ext(getattr(c.bus, rdn)((c.r[0] + c.r[Mr(op)]) & M32))
    elif mode == '@(d,Rm)':           # mov.l @(disp,Rm),Rn
        def f(c, op, pc): c.r[N(op)] = ext(getattr(c.bus, rdn)((c.r[Mr(op)] + (op & 0xF) * size) & M32))
    elif mode == '@(d,Rm),R0':        # mov.b/w @(disp,Rm),R0: Rm in bits 7-4
        def f(c, op, pc): c.r[0] = ext(getattr(c.bus, rdn)((c.r[Mr(op)] + (op & 0xF) * size) & M32))
    elif mode == '@(d,GBR)':
        def f(c, op, pc): c.r[0] = ext(getattr(c.bus, rdn)((c.gbr + (op & 0xFF) * size) & M32))
    return f


def mk_store(size, mode):
    wrn = {1: 'wr8', 2: 'wr16', 4: 'wr32'}[size]; mask = (1 << (8 * size)) - 1
    if mode == '@Rn':
        def f(c, op, pc): getattr(c.bus, wrn)(c.r[N(op)], c.r[Mr(op)] & mask)
    elif mode == '@-Rn':
        def f(c, op, pc):
            n, m = N(op), Mr(op); v = c.r[m] & mask
            a = (c.r[n] - size) & M32; getattr(c.bus, wrn)(a, v); c.r[n] = a
    elif mode == '@(R0,Rn)':
        def f(c, op, pc): getattr(c.bus, wrn)((c.r[0] + c.r[N(op)]) & M32, c.r[Mr(op)] & mask)
    elif mode == '@(d,Rn)':           # mov.l Rm,@(disp,Rn)
        def f(c, op, pc): getattr(c.bus, wrn)((c.r[N(op)] + (op & 0xF) * size) & M32, c.r[Mr(op)] & mask)
    elif mode == 'R0,@(d,Rn)':        # mov.b/w R0,@(disp,Rn): Rn in bits 7-4
        def f(c, op, pc): getattr(c.bus, wrn)((c.r[Mr(op)] + (op & 0xF) * size) & M32, c.r[0] & mask)
    elif mode == '@(d,GBR)':
        def f(c, op, pc): getattr(c.bus, wrn)((c.gbr + (op & 0xFF) * size) & M32, c.r[0] & mask)
    return f


# arithmetic
def _add(c, op, pc): n = N(op); c.r[n] = (c.r[n] + c.r[Mr(op)]) & M32
def _addi(c, op, pc): n = N(op); c.r[n] = (c.r[n] + s8(op & 0xFF)) & M32
def _addc(c, op, pc):
    n = N(op); s = c.r[n] + c.r[Mr(op)] + c.t(); c.r[n] = s & M32; c.set_t(s >> 32)
def _addv(c, op, pc):
    n = N(op); s = s32(c.r[n]) + s32(c.r[Mr(op)]); c.r[n] = s & M32; c.set_t(s > 0x7FFFFFFF or s < -0x80000000)
def _sub(c, op, pc): n = N(op); c.r[n] = (c.r[n] - c.r[Mr(op)]) & M32
def _subc(c, op, pc):
    n = N(op); s = c.r[n] - c.r[Mr(op)] - c.t(); c.r[n] = s & M32; c.set_t(s < 0)
def _subv(c, op, pc):
    n = N(op); s = s32(c.r[n]) - s32(c.r[Mr(op)]); c.r[n] = s & M32; c.set_t(s > 0x7FFFFFFF or s < -0x80000000)
def _neg(c, op, pc): c.r[N(op)] = (-c.r[Mr(op)]) & M32
def _negc(c, op, pc):
    s = 0 - c.r[Mr(op)] - c.t(); c.r[N(op)] = s & M32; c.set_t(s < 0)
def _cmp(kind):
    def f(c, op, pc):
        a, b = c.r[N(op)], c.r[Mr(op)]
        if kind == 'eq': t = a == b
        elif kind == 'hs': t = a >= b
        elif kind == 'ge': t = s32(a) >= s32(b)
        elif kind == 'hi': t = a > b
        elif kind == 'gt': t = s32(a) > s32(b)
        elif kind == 'str':
            x = a ^ b; t = any(((x >> s) & 0xFF) == 0 for s in (0, 8, 16, 24))
        c.set_t(t)
    return f
def _cmpeq_i(c, op, pc): c.set_t(c.r[0] == (s8(op & 0xFF) & M32))
def _cmppz(c, op, pc): c.set_t(s32(c.r[N(op)]) >= 0)
def _cmppl(c, op, pc): c.set_t(s32(c.r[N(op)]) > 0)
def _dt(c, op, pc): n = N(op); c.r[n] = (c.r[n] - 1) & M32; c.set_t(c.r[n] == 0)
def _exts_b(c, op, pc): c.r[N(op)] = s8(c.r[Mr(op)] & 0xFF) & M32
def _exts_w(c, op, pc): c.r[N(op)] = s16(c.r[Mr(op)] & 0xFFFF) & M32
def _extu_b(c, op, pc): c.r[N(op)] = c.r[Mr(op)] & 0xFF
def _extu_w(c, op, pc): c.r[N(op)] = c.r[Mr(op)] & 0xFFFF
def _mull(c, op, pc): c.macl = (c.r[N(op)] * c.r[Mr(op)]) & M32
def _mulsw(c, op, pc): c.macl = (s16(c.r[N(op)] & 0xFFFF) * s16(c.r[Mr(op)] & 0xFFFF)) & M32
def _muluw(c, op, pc): c.macl = ((c.r[N(op)] & 0xFFFF) * (c.r[Mr(op)] & 0xFFFF)) & M32
def _dmuls(c, op, pc):
    p = (s32(c.r[N(op)]) * s32(c.r[Mr(op)])) & 0xFFFFFFFFFFFFFFFF; c.mach = p >> 32; c.macl = p & M32
def _dmulu(c, op, pc):
    p = c.r[N(op)] * c.r[Mr(op)]; c.mach = (p >> 32) & M32; c.macl = p & M32
def _div0s(c, op, pc):
    q = c.r[N(op)] >> 31; m = c.r[Mr(op)] >> 31
    c.sr = (c.sr & ~(SH2.Q | SH2.Mb)) | (q << 8) | (m << 9); c.set_t(q != m)
def _div0u(c, op, pc): c.sr &= ~(SH2.Q | SH2.Mb | 1)
def _div1(c, op, pc):
    n, m = N(op), Mr(op)
    old_q = (c.sr >> 8) & 1; M = (c.sr >> 9) & 1
    q = (c.r[n] >> 31) & 1
    rn = ((c.r[n] << 1) | c.t()) & M32
    tmp0 = rn; rm = c.r[m]
    if old_q == M:
        rn = (rn - rm) & M32; carry = rn > tmp0          # borrow
    else:
        rn = (rn + rm) & M32; carry = rn < tmp0          # carry
    if old_q == 0:
        if M == 0: q = carry if q == 0 else (not carry)
        else: q = (not carry) if q == 0 else carry
    else:
        if M == 0: q = carry if q == 0 else (not carry)
        else: q = (not carry) if q == 0 else carry
    q = 1 if q else 0
    c.r[n] = rn
    c.sr = (c.sr & ~SH2.Q) | (q << 8); c.set_t(q == M)
def _macl(c, op, pc):                     # mac.l @Rm+,@Rn+   (MACL() in the SH-2E software manual)
    n, m = N(op), Mr(op)
    tn = s32(c.bus.rd32(c.r[n])); c.r[n] = (c.r[n] + 4) & M32
    tm = s32(c.bus.rd32(c.r[m])); c.r[m] = (c.r[m] + 4) & M32
    p = (tn * tm) & 0xFFFFFFFFFFFFFFFF
    res2, res0 = p >> 32, p & M32
    if c.sr & SH2.S:                      # 48-bit saturating add; only MACH bits 15-0 are added
        r0 = (c.macl + res0) & M32
        if c.macl > r0: res2 += 1
        res2 = (res2 + (c.mach & 0xFFFF)) & M32
        if s32(res2) < 0 and res2 < 0xFFFF8000: res2, r0 = 0x00008000, 0
        if s32(res2) > 0 and res2 > 0x00007FFF: res2, r0 = 0x00007FFF, M32
        c.mach, c.macl = res2, r0
    else:
        mac = ((c.mach << 32) | c.macl) + p
        mac &= 0xFFFFFFFFFFFFFFFF; c.mach = mac >> 32; c.macl = mac & M32
def _macw(c, op, pc):                     # mac.w @Rm+,@Rn+   (MACW() in the SH-2E software manual)
    n, m = N(op), Mr(op)
    a = s16(c.bus.rd16(c.r[n])); c.r[n] = (c.r[n] + 2) & M32
    b = s16(c.bus.rd16(c.r[m])); c.r[m] = (c.r[m] + 2) & M32
    prod = a * b
    if c.sr & SH2.S:                      # 32-bit saturating add into MACL. The manual's text says
        old = s32(c.macl); v = old + prod # MACH bit 0 is set on overflow; its operation code does not
        c.macl = (0x7FFFFFFF if v > 0x7FFFFFFF else 0x80000000 if v < -0x80000000 else v & M32)
    else:
        mac = ((c.mach << 32) | c.macl) + prod
        mac &= 0xFFFFFFFFFFFFFFFF; c.mach = mac >> 32; c.macl = mac & M32

# logic
def _and(c, op, pc): c.r[N(op)] &= c.r[Mr(op)]
def _or(c, op, pc): c.r[N(op)] |= c.r[Mr(op)]
def _xor(c, op, pc): c.r[N(op)] ^= c.r[Mr(op)]
def _not(c, op, pc): c.r[N(op)] = ~c.r[Mr(op)] & M32
def _tst(c, op, pc): c.set_t((c.r[N(op)] & c.r[Mr(op)]) == 0)
def _and_i(c, op, pc): c.r[0] &= op & 0xFF
def _or_i(c, op, pc): c.r[0] |= op & 0xFF
def _xor_i(c, op, pc): c.r[0] ^= op & 0xFF
def _tst_i(c, op, pc): c.set_t((c.r[0] & op & 0xFF) == 0)
def _gbr_b(kind):
    def f(c, op, pc):
        a = (c.gbr + c.r[0]) & M32; v = c.bus.rd8(a); i = op & 0xFF
        if kind == 'tst': c.set_t((v & i) == 0); return
        v = {'and': v & i, 'or': v | i, 'xor': v ^ i}[kind]; c.bus.wr8(a, v)
    return f
def _tas(c, op, pc):
    a = c.r[N(op)]; v = c.bus.rd8(a); c.set_t(v == 0); c.bus.wr8(a, v | 0x80)
def _swapb(c, op, pc):
    v = c.r[Mr(op)]; c.r[N(op)] = (v & 0xFFFF0000) | ((v & 0xFF) << 8) | ((v >> 8) & 0xFF)
def _swapw(c, op, pc):
    v = c.r[Mr(op)]; c.r[N(op)] = ((v << 16) | (v >> 16)) & M32
def _xtrct(c, op, pc):
    n = N(op); c.r[n] = ((c.r[Mr(op)] << 16) | (c.r[n] >> 16)) & M32

# shifts
def _shll(c, op, pc): n = N(op); c.set_t(c.r[n] >> 31); c.r[n] = (c.r[n] << 1) & M32
def _shlr(c, op, pc): n = N(op); c.set_t(c.r[n] & 1); c.r[n] >>= 1
def _shar(c, op, pc): n = N(op); v = c.r[n]; c.set_t(v & 1); c.r[n] = (v >> 1) | (v & 0x80000000)
def _rotl(c, op, pc): n = N(op); v = c.r[n]; c.set_t(v >> 31); c.r[n] = ((v << 1) | (v >> 31)) & M32
def _rotr(c, op, pc): n = N(op); v = c.r[n]; c.set_t(v & 1); c.r[n] = (v >> 1) | ((v & 1) << 31)
def _rotcl(c, op, pc): n = N(op); v = c.r[n]; t = c.t(); c.set_t(v >> 31); c.r[n] = ((v << 1) | t) & M32
def _rotcr(c, op, pc): n = N(op); v = c.r[n]; t = c.t(); c.set_t(v & 1); c.r[n] = (v >> 1) | (t << 31)
def _shift(k, left):
    def f(c, op, pc):
        n = N(op); c.r[n] = ((c.r[n] << k) & M32) if left else (c.r[n] >> k)
    return f

# branches
def _bt(c, op, pc):
    if c.t(): c.pc = (pc + 4 + s8(op & 0xFF) * 2) & M32
def _bf(c, op, pc):
    if not c.t(): c.pc = (pc + 4 + s8(op & 0xFF) * 2) & M32
def _bts(c, op, pc):
    if c.t(): c.delayed(pc, pc + 4 + s8(op & 0xFF) * 2)
def _bfs(c, op, pc):
    if not c.t(): c.delayed(pc, pc + 4 + s8(op & 0xFF) * 2)
def _bra(c, op, pc): c.delayed(pc, pc + 4 + s12(op & 0xFFF) * 2)
def _bsr(c, op, pc): c.pr = (pc + 4) & M32; c.delayed(pc, pc + 4 + s12(op & 0xFFF) * 2)
def _braf(c, op, pc): c.delayed(pc, pc + 4 + c.r[N(op)])
def _bsrf(c, op, pc): c.pr = (pc + 4) & M32; c.delayed(pc, pc + 4 + c.r[N(op)])
def _jmp(c, op, pc): c.delayed(pc, c.r[N(op)])
def _jsr(c, op, pc): c.pr = (pc + 4) & M32; c.delayed(pc, c.r[N(op)])
def _rts(c, op, pc): c.delayed(pc, c.pr)
def _rte(c, op, pc):
    target = c.bus.rd32(c.r[15]); c.r[15] = (c.r[15] + 4) & M32
    c.sr = c.bus.rd32(c.r[15]) & 0x3F3; c.r[15] = (c.r[15] + 4) & M32
    c.delayed(pc, target)
def _trapa(c, op, pc): c.exception(op & 0xFF, (pc + 2) & M32)

# system
def _nop(c, op, pc): pass
def _clrt(c, op, pc): c.set_t(0)
def _sett(c, op, pc): c.set_t(1)
def _clrmac(c, op, pc): c.mach = c.macl = 0
def _movt(c, op, pc): c.r[N(op)] = c.t()
def _sleep(c, op, pc): c.halted = True
REG = {'sr': 'sr', 'gbr': 'gbr', 'vbr': 'vbr', 'mach': 'mach', 'macl': 'macl', 'pr': 'pr', 'fpul': 'fpul', 'fpscr': 'fpscr'}
def _wrreg(c, name, v):
    if name == 'sr': v &= 0x3F3
    elif name == 'fpscr': v = (v & FPSCR_RW) | FPSCR_FIXED   # manual figure 4.2
    setattr(c, name, v & M32)
def _sts(name):
    def f(c, op, pc): c.r[N(op)] = getattr(c, name)
    return f
def _stsl(name):
    def f(c, op, pc):
        n = N(op); a = (c.r[n] - 4) & M32; c.bus.wr32(a, getattr(c, name)); c.r[n] = a
    return f
def _lds(name):
    def f(c, op, pc): _wrreg(c, name, c.r[N(op)])
    return f
def _ldsl(name):
    def f(c, op, pc):
        n = N(op); v = c.bus.rd32(c.r[n]); c.r[n] = (c.r[n] + 4) & M32; _wrreg(c, name, v)
    return f

# FPU (SH-2E), following the operation code in the SH-2E software manual (REJ09B0316, 7.3).
# Types as data_type_of(): denormals count as zero (sign kept); bit 22 SET marks a signalling NaN.
CV, CZ, EV, EZ, FV, FZ = 1 << 16, 1 << 15, 1 << 11, 1 << 10, 1 << 6, 1 << 5
FPSCR_RW = CV | CZ | EV | EZ | FV | FZ      # every other bit is fixed: DN = 1, RM = 01, rest 0
FPSCR_FIXED = 0x00040001
class FPUTrap(Exception): pass

def ftype(x):
    a = x & 0x7FFFFFFF
    if a < 0x00800000: return 'Z'
    if a < 0x7F800000: return 'N'
    if a == 0x7F800000: return 'I'
    return 's' if a & 0x00400000 else 'q'
def fsign(x): return x >> 31
def finf(sg): return 0xFF800000 if sg else 0x7F800000
def fzero(sg): return 0x80000000 if sg else 0
def fval(x): return f_from(x) if ftype(x) == 'N' else Fraction(0)
def f_round(v, sg):
    """exact value -> float32, round toward zero; overflow -> largest finite, underflow -> signed 0"""
    if v == 0: return fzero(sg)
    return f_to(v, v < 0)
def f_invalid(c):
    c.fpscr |= CV | FV
    if c.fpscr & EV: raise FPUTrap
def f_dz(c):
    c.fpscr |= CZ | FZ
    if c.fpscr & EZ: raise FPUTrap
def f_clear(c): c.fpscr &= ~(CV | CZ)

def fadd(c, x, y):
    """y + x as FADD FRm(x),FRn(y) computes it; returns the new FRn"""
    tx, ty = ftype(x), ftype(y)
    if 's' in (tx, ty): f_invalid(c); return QNAN
    if 'q' in (tx, ty): return QNAN
    if tx == 'I':
        if ty == 'I' and fsign(x) != fsign(y): f_invalid(c); return QNAN
        return finf(fsign(x))
    if ty == 'I': return finf(fsign(y))
    if tx == 'Z' and ty == 'Z': return fzero(fsign(x) & fsign(y))
    v = fval(x) + fval(y)
    return f_round(v, 0)                   # exact zero of a NORM sum is +0 in RZ
def fmul(c, x, y):
    tx, ty = ftype(x), ftype(y); sg = fsign(x) ^ fsign(y)
    if 's' in (tx, ty): f_invalid(c); return QNAN
    if 'q' in (tx, ty): return QNAN
    if (tx == 'Z' and ty == 'I') or (tx == 'I' and ty == 'Z'): f_invalid(c); return QNAN
    if 'I' in (tx, ty): return finf(sg)
    if 'Z' in (tx, ty): return fzero(sg)
    return f_round(fval(x) * fval(y), sg)
def fdiv(c, m, n):
    """FRn / FRm"""
    tm, tn = ftype(m), ftype(n); sg = fsign(m) ^ fsign(n)
    if 's' in (tm, tn): f_invalid(c); return QNAN
    if 'q' in (tm, tn): return QNAN
    if tm == 'Z':
        if tn == 'Z': f_invalid(c); return QNAN
        if tn == 'I': return finf(sg)
        f_dz(c); return finf(sg)
    if tm == 'I':
        if tn == 'I': f_invalid(c); return QNAN
        return fzero(sg)
    if tn == 'I': return finf(sg)
    if tn == 'Z': return fzero(sg)
    return f_round(fval(n) / fval(m), sg)

def _fpu(fn):
    """run an FPU operation; on an enabled exception the destination is left as it was and
    the FPU exception (vector 13) is taken, returning to the next instruction"""
    def f(c, op, pc):
        f_clear(c)
        try: fn(c, N(op), Mr(op))
        except FPUTrap: c.exception(13, (pc + 2) & M32)
    return f
def _fadd(c, n, m): c.f[n] = fadd(c, c.f[m], c.f[n])
def _fsub(c, n, m): c.f[n] = fadd(c, c.f[m] ^ 0x80000000 if ftype(c.f[m]) not in 'qs' else c.f[m], c.f[n])
def _fmul(c, n, m): c.f[n] = fmul(c, c.f[m], c.f[n])
def _fdiv(c, n, m): c.f[n] = fdiv(c, c.f[m], c.f[n])
def _fmac_(c, n, m):                       # FMUL(FR0, tmp = FRm), then FADD(tmp, FRn): two roundings
    t = fmul(c, c.f[0], c.f[m]); keep = c.fpscr
    f_clear(c); c.f[n] = fadd(c, t, c.f[n]); c.fpscr |= keep
def fcmp_chk(m, n):
    tm, tn = ftype(m), ftype(n)
    if 's' in (tm, tn): return 'INV'
    if 'q' in (tm, tn): return 'UO'
    if tm == 'I' or tn == 'I':
        if tm == 'I' and tn == 'I' and fsign(m) == fsign(n): return 'EQ'
        if tn == 'I': return 'NOTGT' if fsign(n) else 'GT'
        return 'GT' if fsign(m) else 'NOTGT'
    a, b = fval(n), fval(m)
    return 'EQ' if a == b else 'GT' if a > b else 'NOTGT'
def _fcmp(kind):
    def fn(c, n, m):
        r = fcmp_chk(c.f[m], c.f[n])
        if r == 'INV' or (kind == 'gt' and r == 'UO'):
            f_invalid(c); c.set_t(0); return
        c.set_t(r == ('EQ' if kind == 'eq' else 'GT'))
    return fn
def _fneg_(c, n, m):
    t = ftype(c.f[n])
    if t == 's': f_invalid(c); c.f[n] = QNAN
    elif t == 'q': c.f[n] = QNAN
    elif t == 'Z': c.f[n] = fzero(1 - fsign(c.f[n]))
    else: c.f[n] ^= 0x80000000
def _fabs_(c, n, m):
    t = ftype(c.f[n])
    if t == 's': f_invalid(c); c.f[n] = QNAN
    elif t == 'q': c.f[n] = QNAN
    elif t == 'Z': c.f[n] = 0
    else: c.f[n] &= 0x7FFFFFFF
def _ftrc_(c, n, m):                       # FTRC FRm,FPUL (register field in bits 11-8)
    x = c.f[n]
    if fsign(x) == 0:
        if (x & 0x7FFFFFFF) > 0x7F800000: bad = 1      # NaN: invalid, -MAX
        elif x > 0x4EFFFFFF: bad = 0                   # +out of range / +INF: invalid, +MAX
        else: bad = None
    else:
        bad = 1 if x > 0xCF000000 else None            # -out of range / -INF / NaN: -MAX
    if bad is not None:
        f_invalid(c); c.fpul = 0x80000000 if bad else 0x7FFFFFFF; return
    c.fpul = int(fval(x)) & M32           # toward zero
def _float_(c, n, m): c.f[n] = f_round(Fraction(s32(c.fpul)), 0)
def _fmov(c, op, pc): c.f[N(op)] = c.f[Mr(op)]
def _fmov_ld(mode):
    def f(c, op, pc):
        n, m = N(op), Mr(op)
        if mode == '@Rm': c.f[n] = c.bus.rd32(c.r[m])
        elif mode == '@Rm+':
            c.f[n] = c.bus.rd32(c.r[m]); c.r[m] = (c.r[m] + 4) & M32
        else: c.f[n] = c.bus.rd32((c.r[0] + c.r[m]) & M32)
    return f
def _fmov_st(mode):
    def f(c, op, pc):
        n, m = N(op), Mr(op)
        if mode == '@Rn': c.bus.wr32(c.r[n], c.f[m])
        elif mode == '@-Rn':
            a = (c.r[n] - 4) & M32; c.bus.wr32(a, c.f[m]); c.r[n] = a
        else: c.bus.wr32((c.r[0] + c.r[n]) & M32, c.f[m])
    return f
def _fsts(c, op, pc): c.f[N(op)] = c.fpul
def _flds(c, op, pc): c.fpul = c.f[N(op)]
def _fldi0(c, op, pc): c.f[N(op)] = 0
def _fldi1(c, op, pc): c.f[N(op)] = 0x3F800000
_fbin = lambda kind: _fpu({'add': _fadd, 'sub': _fsub, 'mul': _fmul, 'div': _fdiv}[kind])
_float = _fpu(_float_); _ftrc = _fpu(_ftrc_); _fneg = _fpu(_fneg_); _fabs = _fpu(_fabs_)
_fmac = _fpu(_fmac_)
_fcmp_op = _fcmp
_fcmp = lambda kind: _fpu(_fcmp_op(kind))


# ==================================================================== decode table
# (pattern, name for the capstone check, handler, is_branch)  n/m/d/i = operand bits
PATTERNS = [
    ('0000nnnn00000010', 'stc', _sts('sr'), 0), ('0000nnnn00010010', 'stc', _sts('gbr'), 0),
    ('0000nnnn00100010', 'stc', _sts('vbr'), 0),
    ('0000mmmm00000011', 'bsrf', _bsrf, 1), ('0000mmmm00100011', 'braf', _braf, 1),
    ('0000nnnnmmmm0100', 'mov.b', mk_store(1, '@(R0,Rn)'), 0), ('0000nnnnmmmm0101', 'mov.w', mk_store(2, '@(R0,Rn)'), 0),
    ('0000nnnnmmmm0110', 'mov.l', mk_store(4, '@(R0,Rn)'), 0), ('0000nnnnmmmm0111', 'mul.l', _mull, 0),
    ('0000000000001000', 'clrt', _clrt, 0), ('0000000000011000', 'sett', _sett, 0), ('0000000000101000', 'clrmac', _clrmac, 0),
    ('0000000000001001', 'nop', _nop, 0), ('0000000000011001', 'div0u', _div0u, 0), ('0000nnnn00101001', 'movt', _movt, 0),
    ('0000nnnn00001010', 'sts', _sts('mach'), 0), ('0000nnnn00011010', 'sts', _sts('macl'), 0),
    ('0000nnnn00101010', 'sts', _sts('pr'), 0), ('0000nnnn01011010', 'sts', _sts('fpul'), 0),
    ('0000nnnn01101010', 'sts', _sts('fpscr'), 0),
    ('0000000000001011', 'rts', _rts, 1), ('0000000000011011', 'sleep', _sleep, 0), ('0000000000101011', 'rte', _rte, 1),
    ('0000nnnnmmmm1100', 'mov.b', mk_load(1, '@(R0,Rm)'), 0), ('0000nnnnmmmm1101', 'mov.w', mk_load(2, '@(R0,Rm)'), 0),
    ('0000nnnnmmmm1110', 'mov.l', mk_load(4, '@(R0,Rm)'), 0), ('0000nnnnmmmm1111', 'mac.l', _macl, 0),
    ('0001nnnnmmmmdddd', 'mov.l', mk_store(4, '@(d,Rn)'), 0),
    ('0010nnnnmmmm0000', 'mov.b', mk_store(1, '@Rn'), 0), ('0010nnnnmmmm0001', 'mov.w', mk_store(2, '@Rn'), 0),
    ('0010nnnnmmmm0010', 'mov.l', mk_store(4, '@Rn'), 0), ('0010nnnnmmmm0100', 'mov.b', mk_store(1, '@-Rn'), 0),
    ('0010nnnnmmmm0101', 'mov.w', mk_store(2, '@-Rn'), 0), ('0010nnnnmmmm0110', 'mov.l', mk_store(4, '@-Rn'), 0),
    ('0010nnnnmmmm0111', 'div0s', _div0s, 0), ('0010nnnnmmmm1000', 'tst', _tst, 0), ('0010nnnnmmmm1001', 'and', _and, 0),
    ('0010nnnnmmmm1010', 'xor', _xor, 0), ('0010nnnnmmmm1011', 'or', _or, 0), ('0010nnnnmmmm1100', 'cmp/str', _cmp('str'), 0),
    ('0010nnnnmmmm1101', 'xtrct', _xtrct, 0), ('0010nnnnmmmm1110', 'mulu.w', _muluw, 0), ('0010nnnnmmmm1111', 'muls.w', _mulsw, 0),
    ('0011nnnnmmmm0000', 'cmp/eq', _cmp('eq'), 0), ('0011nnnnmmmm0010', 'cmp/hs', _cmp('hs'), 0),
    ('0011nnnnmmmm0011', 'cmp/ge', _cmp('ge'), 0), ('0011nnnnmmmm0100', 'div1', _div1, 0),
    ('0011nnnnmmmm0101', 'dmulu.l', _dmulu, 0), ('0011nnnnmmmm0110', 'cmp/hi', _cmp('hi'), 0),
    ('0011nnnnmmmm0111', 'cmp/gt', _cmp('gt'), 0), ('0011nnnnmmmm1000', 'sub', _sub, 0),
    ('0011nnnnmmmm1010', 'subc', _subc, 0), ('0011nnnnmmmm1011', 'subv', _subv, 0),
    ('0011nnnnmmmm1100', 'add', _add, 0), ('0011nnnnmmmm1101', 'dmuls.l', _dmuls, 0),
    ('0011nnnnmmmm1110', 'addc', _addc, 0), ('0011nnnnmmmm1111', 'addv', _addv, 0),
    ('0100nnnn00000000', 'shll', _shll, 0), ('0100nnnn00000001', 'shlr', _shlr, 0),
    ('0100nnnn00000010', 'sts.l', _stsl('mach'), 0), ('0100nnnn00000011', 'stc.l', _stsl('sr'), 0),
    ('0100nnnn00000100', 'rotl', _rotl, 0), ('0100nnnn00000101', 'rotr', _rotr, 0),
    ('0100mmmm00000110', 'lds.l', _ldsl('mach'), 0), ('0100mmmm00000111', 'ldc.l', _ldsl('sr'), 0),
    ('0100nnnn00001000', 'shll2', _shift(2, 1), 0), ('0100nnnn00001001', 'shlr2', _shift(2, 0), 0),
    ('0100mmmm00001010', 'lds', _lds('mach'), 0), ('0100nnnn00001011', 'jsr', _jsr, 1),
    ('0100mmmm00001110', 'ldc', _lds('sr'), 0), ('0100nnnnmmmm1111', 'mac.w', _macw, 0),
    ('0100nnnn00010000', 'dt', _dt, 0), ('0100nnnn00010001', 'cmp/pz', _cmppz, 0),
    ('0100nnnn00010010', 'sts.l', _stsl('macl'), 0), ('0100nnnn00010011', 'stc.l', _stsl('gbr'), 0),
    ('0100nnnn00010101', 'cmp/pl', _cmppl, 0), ('0100mmmm00010110', 'lds.l', _ldsl('macl'), 0),
    ('0100mmmm00010111', 'ldc.l', _ldsl('gbr'), 0), ('0100nnnn00011000', 'shll8', _shift(8, 1), 0),
    ('0100nnnn00011001', 'shlr8', _shift(8, 0), 0), ('0100mmmm00011010', 'lds', _lds('macl'), 0),
    ('0100nnnn00011011', 'tas.b', _tas, 0), ('0100mmmm00011110', 'ldc', _lds('gbr'), 0),
    ('0100nnnn00100000', 'shal', _shll, 0), ('0100nnnn00100001', 'shar', _shar, 0),
    ('0100nnnn00100010', 'sts.l', _stsl('pr'), 0), ('0100nnnn00100011', 'stc.l', _stsl('vbr'), 0),
    ('0100nnnn00100100', 'rotcl', _rotcl, 0), ('0100nnnn00100101', 'rotcr', _rotcr, 0),
    ('0100mmmm00100110', 'lds.l', _ldsl('pr'), 0), ('0100mmmm00100111', 'ldc.l', _ldsl('vbr'), 0),
    ('0100nnnn00101000', 'shll16', _shift(16, 1), 0), ('0100nnnn00101001', 'shlr16', _shift(16, 0), 0),
    ('0100mmmm00101010', 'lds', _lds('pr'), 0), ('0100nnnn00101011', 'jmp', _jmp, 1),
    ('0100mmmm00101110', 'ldc', _lds('vbr'), 0),
    ('0100nnnn01010010', 'sts.l', _stsl('fpul'), 0), ('0100nnnn01100010', 'sts.l', _stsl('fpscr'), 0),
    ('0100mmmm01010110', 'lds.l', _ldsl('fpul'), 0), ('0100mmmm01100110', 'lds.l', _ldsl('fpscr'), 0),
    ('0100mmmm01011010', 'lds', _lds('fpul'), 0), ('0100mmmm01101010', 'lds', _lds('fpscr'), 0),
    ('0101nnnnmmmmdddd', 'mov.l', mk_load(4, '@(d,Rm)'), 0),
    ('0110nnnnmmmm0000', 'mov.b', mk_load(1, '@Rm'), 0), ('0110nnnnmmmm0001', 'mov.w', mk_load(2, '@Rm'), 0),
    ('0110nnnnmmmm0010', 'mov.l', mk_load(4, '@Rm'), 0), ('0110nnnnmmmm0011', 'mov', _mov_rr, 0),
    ('0110nnnnmmmm0100', 'mov.b', mk_load(1, '@Rm+'), 0), ('0110nnnnmmmm0101', 'mov.w', mk_load(2, '@Rm+'), 0),
    ('0110nnnnmmmm0110', 'mov.l', mk_load(4, '@Rm+'), 0), ('0110nnnnmmmm0111', 'not', _not, 0),
    ('0110nnnnmmmm1000', 'swap.b', _swapb, 0), ('0110nnnnmmmm1001', 'swap.w', _swapw, 0),
    ('0110nnnnmmmm1010', 'negc', _negc, 0), ('0110nnnnmmmm1011', 'neg', _neg, 0),
    ('0110nnnnmmmm1100', 'extu.b', _extu_b, 0), ('0110nnnnmmmm1101', 'extu.w', _extu_w, 0),
    ('0110nnnnmmmm1110', 'exts.b', _exts_b, 0), ('0110nnnnmmmm1111', 'exts.w', _exts_w, 0),
    ('0111nnnniiiiiiii', 'add', _addi, 0),
    ('10000000nnnndddd', 'mov.b', mk_store(1, 'R0,@(d,Rn)'), 0), ('10000001nnnndddd', 'mov.w', mk_store(2, 'R0,@(d,Rn)'), 0),
    ('10000100mmmmdddd', 'mov.b', mk_load(1, '@(d,Rm),R0'), 0), ('10000101mmmmdddd', 'mov.w', mk_load(2, '@(d,Rm),R0'), 0),
    ('10001000iiiiiiii', 'cmp/eq', _cmpeq_i, 0), ('10001001dddddddd', 'bt', _bt, 1),
    ('10001011dddddddd', 'bf', _bf, 1), ('10001101dddddddd', 'bt/s', _bts, 1), ('10001111dddddddd', 'bf/s', _bfs, 1),
    ('1001nnnndddddddd', 'mov.w', _movw_pc, 0), ('1010dddddddddddd', 'bra', _bra, 1),
    ('1011dddddddddddd', 'bsr', _bsr, 1),
    ('11000000dddddddd', 'mov.b', mk_store(1, '@(d,GBR)'), 0), ('11000001dddddddd', 'mov.w', mk_store(2, '@(d,GBR)'), 0),
    ('11000010dddddddd', 'mov.l', mk_store(4, '@(d,GBR)'), 0), ('11000011iiiiiiii', 'trapa', _trapa, 1),
    ('11000100dddddddd', 'mov.b', mk_load(1, '@(d,GBR)'), 0), ('11000101dddddddd', 'mov.w', mk_load(2, '@(d,GBR)'), 0),
    ('11000110dddddddd', 'mov.l', mk_load(4, '@(d,GBR)'), 0), ('11000111dddddddd', 'mova', _mova, 0),
    ('11001000iiiiiiii', 'tst', _tst_i, 0), ('11001001iiiiiiii', 'and', _and_i, 0),
    ('11001010iiiiiiii', 'xor', _xor_i, 0), ('11001011iiiiiiii', 'or', _or_i, 0),
    ('11001100iiiiiiii', 'tst.b', _gbr_b('tst'), 0), ('11001101iiiiiiii', 'and.b', _gbr_b('and'), 0),
    ('11001110iiiiiiii', 'xor.b', _gbr_b('xor'), 0), ('11001111iiiiiiii', 'or.b', _gbr_b('or'), 0),
    ('1101nnnndddddddd', 'mov.l', _movl_pc, 0), ('1110nnnniiiiiiii', 'mov', _mov_i, 0),
    ('1111nnnnmmmm0000', 'fadd', _fbin('add'), 0), ('1111nnnnmmmm0001', 'fsub', _fbin('sub'), 0),
    ('1111nnnnmmmm0010', 'fmul', _fbin('mul'), 0), ('1111nnnnmmmm0011', 'fdiv', _fbin('div'), 0),
    ('1111nnnnmmmm0100', 'fcmp/eq', _fcmp('eq'), 0), ('1111nnnnmmmm0101', 'fcmp/gt', _fcmp('gt'), 0),
    ('1111nnnnmmmm0110', 'fmov.s', _fmov_ld('@(R0,Rm)'), 0), ('1111nnnnmmmm0111', 'fmov.s', _fmov_st('@(R0,Rn)'), 0),
    ('1111nnnnmmmm1000', 'fmov.s', _fmov_ld('@Rm'), 0), ('1111nnnnmmmm1001', 'fmov.s', _fmov_ld('@Rm+'), 0),
    ('1111nnnnmmmm1010', 'fmov.s', _fmov_st('@Rn'), 0), ('1111nnnnmmmm1011', 'fmov.s', _fmov_st('@-Rn'), 0),
    ('1111nnnnmmmm1100', 'fmov', _fmov, 0),
    ('1111nnnn00001101', 'fsts', _fsts, 0), ('1111mmmm00011101', 'flds', _flds, 0),
    ('1111nnnn00101101', 'float', _float, 0), ('1111mmmm00111101', 'ftrc', _ftrc, 0),
    ('1111nnnn01001101', 'fneg', _fneg, 0), ('1111nnnn01011101', 'fabs', _fabs, 0),
    ('1111nnnn10001101', 'fldi0', _fldi0, 0), ('1111nnnn10011101', 'fldi1', _fldi1, 0),
    ('1111nnnnmmmm1110', 'fmac', _fmac, 0),
]

_TABLE = None


def build_table():
    """65536 entries: (handler, name, is_branch); (None, None, 0) = illegal on the SH-2E."""
    global _TABLE
    if _TABLE is not None: return _TABLE
    t = [(None, None, 0)] * 65536
    for pat, name, fn, br in PATTERNS:
        fixed = int(''.join('1' if ch == '1' else '0' for ch in pat), 2)
        mask = int(''.join('1' if ch in '01' else '0' for ch in pat), 2)
        free = [15 - i for i, ch in enumerate(pat) if ch not in '01']
        for k in range(1 << len(free)):
            op = fixed
            for j, bit in enumerate(free):
                if (k >> j) & 1: op |= 1 << bit
            assert t[op][0] is None, (pat, hex(op), t[op][1])
            t[op] = (fn, name, br)
    _TABLE = t
    return t


def name_of(op):
    return build_table()[op][1]
