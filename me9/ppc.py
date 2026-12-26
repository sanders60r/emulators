"""
PowerPC reference core (MPC561/MPC563 "RCPU") for Bosch ME9 firmware, in Python.

Same role as c167.py / c167_exec.py for ME7: a readable, testable reference, not the fast core.
Big-endian 32-bit UISA integer set, FPU (IEEE double held as 64-bit patterns), supervisor
registers, the MPC5xx SPRs and exceptions with the BBC exception table relocation (ETR).

Instructions are decoded once into closures (fn(pc) -> next pc); the cache holds only code
in flash (read-only), code in RAM is decoded on every fetch.

Memory (after the boot sets IMMR[ISB] = 1, on-chip space at 0x400000), see bus.py:
  0x000000-0x1FFFFF  CS0 external flash (the .bin), read-only
  0x400000-0x5FFFFF  on-chip flash space; with FLEN = 0 it goes to CS0 (mirror of the flash),
                     0x5C0000-0x5FFFFF is the DMBR dual mapping of flash 0x1C0000 (calibration)
  0x6F8000-0x6F87FF  DECRAM; 0x6FC000 USIU; 0x700000-0x707FFF IMB modules; 0x780000 CALRAM ctl
  0x7F8000-0x7FFFFF  CALRAM; 0x800000-0x83FFFF CS1 RAM; 0x900000-0x93FFFF CS2
"""
import struct, math

_I = struct.Struct('>I'); _H = struct.Struct('>H'); _D = struct.Struct('>d'); _F = struct.Struct('>f')
_Q = struct.Struct('>Q')
M32 = 0xFFFFFFFF

# MSR bits
EE, PR, FP, ME, FE0, SE, BE, FE1, IP, IR, DR, RI, LE = (0x8000, 0x4000, 0x2000, 0x1000, 0x800,
    0x400, 0x200, 0x100, 0x40, 0x20, 0x10, 0x2, 0x1)
# XER bits
SO, OV, CA = 0x80000000, 0x40000000, 0x20000000

# exception vector offsets
V_RESET, V_MCHECK, V_EXT, V_ALIGN, V_PROGRAM, V_FPUNAVAIL, V_DEC, V_SC, V_TRACE, V_FPASSIST, \
    V_SWEMU = 0x100, 0x200, 0x500, 0x600, 0x700, 0x800, 0x900, 0xC00, 0xD00, 0xE00, 0x1000

SPR_NAMES = {1: 'XER', 8: 'LR', 9: 'CTR', 18: 'DSISR', 19: 'DAR', 22: 'DEC', 26: 'SRR0', 27: 'SRR1',
    80: 'EIE', 81: 'EID', 82: 'NRI', 144: 'CMPA', 148: 'ECR', 149: 'DER', 158: 'ICTRL',
    272: 'SPRG0', 273: 'SPRG1', 274: 'SPRG2', 275: 'SPRG3', 284: 'TBL', 285: 'TBU', 287: 'PVR',
    528: 'MI_GRA', 529: 'EIBADR', 536: 'L2U_GRA', 560: 'BBCMCR', 568: 'L2U_MCR', 638: 'IMMR'}


class Unimplemented(Exception):
    pass


def mask(mb, me):
    """PowerPC MASK(mb, me) for 32-bit rotates (bit 0 = MSB)."""
    if mb <= me:
        return (M32 >> mb) & (M32 << (31 - me)) & M32
    return ((M32 >> mb) | (M32 << (31 - me))) & M32


def rotl(x, n):
    n &= 31
    return ((x << n) | (x >> (32 - n))) & M32 if n else x


def s32(x):
    return x - 0x100000000 if x & 0x80000000 else x


def bits_d(b):
    return _D.unpack(_Q.pack(b))[0]


def d_bits(x):
    return _Q.unpack(_D.pack(x))[0]


def to_single(x):
    """Round a double to single precision (round to nearest), as a Python float."""
    try:
        return _F.unpack(_F.pack(x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def fdiv(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        if a != a or a == 0:
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)


class PPC:
    def __init__(self, bus, partnum=0x35, masknum=0x01):
        self.bus = bus
        self.r = [0] * 32
        self.f = [0] * 32               # FPRs as 64-bit patterns
        self.cr = 0; self.xer = 0; self.lr = 0; self.ctr = 0
        self.msr = 0; self.fpscr = 0
        self.srr0 = self.srr1 = 0
        self.sprg = [0, 0, 0, 0]
        self.spr = {}                   # other SPRs (stored, logged on first use)
        self.partnum, self.masknum = partnum, masknum
        self.immr_lo = 0                # FLEN / ISB bits of IMMR
        self.icount = 0
        self.tb_base = 0; self.tb_div = 16     # instructions per TB tick (set by the board model; 1 CPI)
        self.dec_val = 0; self.dec_at = 0
        self.icache = {}
        self.pc = 0x100
        self.spr_log = {}
        self.exc_log = []               # (icount, vector, srr0)
        self.irq = None                 # callable() -> True if an external interrupt is pending
        self.sivec = None               # callable() -> SIVEC (code in bits 0:7), for BBCMCR[EIR]

    # ---- registers ---------------------------------------------------------------------------
    def reset(self, ip=False):
        self.msr = IP if ip else 0
        self.pc = (0xFFF00000 if ip else 0) + V_RESET

    def immr(self):
        return (self.partnum << 24) | (self.masknum << 16) | self.immr_lo

    def isb_base(self):
        return ((self.immr_lo >> 1) & 7) * 0x400000

    def tb(self):
        return (self.tb_base + self.icount // self.tb_div) & 0xFFFFFFFFFFFFFFFF

    def dec(self):
        return (self.dec_val - (self.icount - self.dec_at) // self.tb_div) & M32

    def mfspr(self, n):
        if n == 1: return self.xer
        if n == 8: return self.lr
        if n == 9: return self.ctr
        if n == 22: return self.dec()
        if n == 26: return self.srr0
        if n == 27: return self.srr1
        if 272 <= n <= 275: return self.sprg[n - 272]
        if n in (268, 284): return self.tb() & M32
        if n in (269, 285): return self.tb() >> 32
        if n == 287: return 0x00020020          # PVR (guess: an MPC5xx value; the code never reads it)
        if n == 638: return self.immr()
        if n in (80, 81, 82): return 0
        self.spr_log.setdefault(('r', n), self.pc)
        return self.spr.get(n, 0)

    def mtspr(self, n, v):
        v &= M32
        if n == 1: self.xer = v & 0xE000007F
        elif n == 8: self.lr = v
        elif n == 9: self.ctr = v
        elif n == 22: self.dec_val = v; self.dec_at = self.icount
        elif n == 26: self.srr0 = v
        elif n == 27: self.srr1 = v
        elif 272 <= n <= 275: self.sprg[n - 272] = v
        elif n == 80: self.msr |= EE | RI
        elif n == 81: self.msr = (self.msr & ~EE) | RI
        elif n == 82: self.msr &= ~(EE | RI)
        elif n == 284: self.tb_base = (self.tb() & ~M32 | v) - self.icount // self.tb_div
        elif n == 285: self.tb_base = ((v << 32) | (self.tb() & M32)) - self.icount // self.tb_div
        elif n == 638: self.immr_lo = v & 0x80E           # FLEN, ISB
        else:
            self.spr_log.setdefault(('w', n), self.pc)
            self.spr[n] = v

    def setcr0(self, v):
        v &= M32
        c = 8 if v & 0x80000000 else (4 if v else 2)
        if self.xer & SO: c |= 1
        self.cr = (self.cr & 0x0FFFFFFF) | (c << 28)

    def cmp_field(self, bf, a, b):
        c = 8 if a < b else (4 if a > b else 2)
        if self.xer & SO: c |= 1
        sh = 28 - 4 * bf
        self.cr = (self.cr & ~(0xF << sh) & M32) | (c << sh)

    # ---- exceptions --------------------------------------------------------------------------
    def vector(self, off):
        if self.msr & IP:
            bbc = self.spr.get(560, 0)
            if off == V_EXT and bbc & 0x800 and self.sivec is not None:   # BBCMCR[EIR]: EEIR
                return (self.spr.get(529, 0) & 0xFFFFF800) + (self.sivec() >> 24) * 2
            if bbc & 0x1000:                           # BBCMCR[ETRE]
                oerc = (bbc >> 6) & 3
                return self.isb_base() + (0, 0x10000, 0x80000, 0x3FE000)[oerc] + (off >> 8) * 8
            return 0xFFF00000 + off
        return off

    def exception(self, off, srr0, srr1_or=0):
        """Take an exception; returns the new PC."""
        self.exc_log.append((self.icount, off, srr0))
        if len(self.exc_log) > 4000: del self.exc_log[:2000]
        self.srr0 = srr0 & M32
        self.srr1 = (self.msr & 0x0000FF73) | srr1_or
        self.msr &= (ME | IP)
        return self.vector(off)

    # ---- run ---------------------------------------------------------------------------------
    def run(self, n, stop=None):
        """Run about n instructions. stop: optional set of PCs to stop at (checked per chunk)."""
        cache = self.icache; dec_ = self.decode
        pc = self.pc; end = self.icount + n
        try:
            while self.icount < end:
                for _ in range(32):
                    f = cache.get(pc)
                    if f is None: f = dec_(pc)
                    pc = f(pc)
                self.icount += 32
                if self.icount >= self.event_at:
                    self.event_at = 1 << 64
                    if self.on_event: self.on_event()
                if stop and pc in stop: break
                # decrementer and external interrupts (checked per chunk)
                if self.msr & EE:
                    if self.dec() & 0x80000000 and not self._dec_seen:
                        self._dec_seen = True
                        pc = self.exception(V_DEC, pc)
                    elif self.irq is not None and self.irq():
                        pc = self.exception(V_EXT, pc)
                if not self.dec() & 0x80000000: self._dec_seen = False
        finally:
            self.pc = pc
        return pc
    _dec_seen = False
    event_at = 1 << 64       # chunk end at which on_event() runs (Python models), like the C core
    on_event = None

    def run_traced(self, n, hist, until=None):
        """Like run(), one instruction at a time, appending each PC to hist (a deque); stops
        after n instructions or at PC `until`. Interrupts are checked at the same 32-instruction
        boundaries as run(), so the path is identical."""
        cache = self.icache; pc = self.pc; end = self.icount + n
        while self.icount < end:
            for _ in range(32):
                hist.append(pc)
                f = cache.get(pc) or self.decode(pc)
                pc = f(pc)
            self.icount += 32
            if self.icount >= self.event_at:
                self.event_at = 1 << 64
                if self.on_event: self.on_event()
            if self.msr & EE:
                if self.dec() & 0x80000000 and not self._dec_seen:
                    self._dec_seen = True
                    hist.append(('exc', V_DEC)); pc = self.exception(V_DEC, pc)
                elif self.irq is not None and self.irq():
                    hist.append(('exc', V_EXT)); pc = self.exception(V_EXT, pc)
            if not self.dec() & 0x80000000: self._dec_seen = False
            if until is not None and until in hist: break
        self.pc = pc
        return pc

    def step(self):
        """One instruction (for tests and tracing)."""
        f = self.icache.get(self.pc) or self.decode(self.pc)
        self.pc = f(self.pc); self.icount += 1
        return self.pc

    def decode(self, pc):
        ins = self.bus.fetch(pc)
        f = _decode(self, ins)
        if self.bus.cacheable(pc): self.icache[pc] = f
        return f


# =============================================================================================
# decoder: returns a closure fn(pc) -> next pc
# =============================================================================================
def _decode(cpu, ins):
    op = ins >> 26
    rD = (ins >> 21) & 31; rA = (ins >> 16) & 31; rB = (ins >> 11) & 31
    simm = ins & 0xFFFF
    if simm & 0x8000: simm -= 0x10000
    uimm = ins & 0xFFFF
    rc = ins & 1
    r = cpu.r; bus = cpu.bus

    def ill(pc):
        raise Unimplemented('0x%08X at 0x%X' % (ins, pc))

    if op == 14:                                                   # addi / li
        if rA == 0:
            v = simm & M32
            def f(pc): r[rD] = v; return pc + 4
        else:
            def f(pc): r[rD] = (r[rA] + simm) & M32; return pc + 4
        return f
    if op == 15:                                                   # addis / lis
        v = (simm << 16) & M32
        if rA == 0:
            def f(pc): r[rD] = v; return pc + 4
        else:
            def f(pc): r[rD] = (r[rA] + v) & M32; return pc + 4
        return f
    if op in (12, 13):                                             # addic / addic.
        def f(pc):
            t = r[rA] + (simm & M32)
            cpu.xer = (cpu.xer | CA) if t > M32 else (cpu.xer & ~CA)
            r[rD] = t & M32
            if op == 13: cpu.setcr0(r[rD])
            return pc + 4
        return f
    if op == 8:                                                    # subfic
        def f(pc):
            t = (~r[rA] & M32) + (simm & M32) + 1
            cpu.xer = (cpu.xer | CA) if t > M32 else (cpu.xer & ~CA)
            r[rD] = t & M32; return pc + 4
        return f
    if op == 7:                                                    # mulli
        def f(pc): r[rD] = (s32(r[rA]) * simm) & M32; return pc + 4
        return f
    if op == 11:                                                   # cmpi
        bf = rD >> 2
        def f(pc): cpu.cmp_field(bf, s32(r[rA]), simm); return pc + 4
        return f
    if op == 10:                                                   # cmpli
        bf = rD >> 2
        def f(pc): cpu.cmp_field(bf, r[rA], uimm); return pc + 4
        return f
    if op in (24, 25, 26, 27, 28, 29):                             # ori oris xori xoris andi. andis.
        u = uimm << 16 if op & 1 else uimm
        if op in (24, 25):
            if ins == 0x60000000:
                return lambda pc: pc + 4                           # nop
            def f(pc): r[rA] = r[rD] | u; return pc + 4
        elif op in (26, 27):
            def f(pc): r[rA] = r[rD] ^ u; return pc + 4
        else:
            def f(pc): r[rA] = v = r[rD] & u; cpu.setcr0(v); return pc + 4
        return f
    if op in (20, 21, 23):                                         # rlwimi rlwinm rlwnm
        sh = rB; mb = (ins >> 6) & 31; me = (ins >> 1) & 31; m = mask(mb, me)
        if op == 21:
            def f(pc):
                v = rotl(r[rD], sh) & m; r[rA] = v
                if rc: cpu.setcr0(v)
                return pc + 4
        elif op == 20:
            def f(pc):
                v = (rotl(r[rD], sh) & m) | (r[rA] & ~m & M32); r[rA] = v
                if rc: cpu.setcr0(v)
                return pc + 4
        else:
            def f(pc):
                v = rotl(r[rD], r[rB] & 31) & m; r[rA] = v
                if rc: cpu.setcr0(v)
                return pc + 4
        return f
    if op == 18:                                                   # b / ba / bl / bla
        li = ins & 0x03FFFFFC
        if li & 0x02000000: li -= 0x04000000
        aa = ins & 2; lk = ins & 1
        def f(pc):
            if lk: cpu.lr = pc + 4
            return (li & M32) if aa else (pc + li) & M32
        return f
    if op == 16:                                                   # bc
        bo, bi = rD, rA
        bd = ins & 0xFFFC
        if bd & 0x8000: bd -= 0x10000
        aa = ins & 2; lk = ins & 1
        return _bc(cpu, bo, bi, lambda pc: (bd & M32) if aa else (pc + bd) & M32, lk)
    if op == 19:
        xo = (ins >> 1) & 0x3FF
        if xo == 16:                                               # bclr
            return _bc(cpu, rD, rA, lambda pc: cpu.lr & ~3, ins & 1, read_first=True)
        if xo == 528:                                              # bcctr
            return _bc(cpu, rD | 4, rA, lambda pc: cpu.ctr & ~3, ins & 1, read_first=True)
        if xo == 50:                                               # rfi
            def f(pc):
                cpu.msr = (cpu.msr & ~0xFF73) | (cpu.srr1 & 0xFF73)
                return cpu.srr0 & ~3
            return f
        if xo in (150, 0x96):                                      # isync
            return lambda pc: pc + 4
        if xo == 0:                                                # mcrf
            sf, df = rA >> 2, rD >> 2
            def f(pc):
                v = (cpu.cr >> (28 - 4 * sf)) & 0xF; sh = 28 - 4 * df
                cpu.cr = (cpu.cr & ~(0xF << sh) & M32) | (v << sh); return pc + 4
            return f
        ops = {257: lambda a, b: a & b, 129: lambda a, b: a & (1 - b), 289: lambda a, b: 1 - (a ^ b),
               225: lambda a, b: 1 - (a & b), 33: lambda a, b: 1 - (a | b), 449: lambda a, b: a | b,
               417: lambda a, b: a | (1 - b), 193: lambda a, b: a ^ b}
        if xo in ops:
            g = ops[xo]
            def f(pc):
                a = (cpu.cr >> (31 - rA)) & 1; b = (cpu.cr >> (31 - rB)) & 1
                v = g(a, b); bit = 1 << (31 - rD)
                cpu.cr = (cpu.cr | bit) if v else (cpu.cr & ~bit & M32); return pc + 4
            return f
        return ill
    if 32 <= op <= 55 and op not in (46, 47):                      # D-form loads/stores
        return _ldst(cpu, op, rD, rA, simm)
    if op == 46:                                                   # lmw
        def f(pc):
            ea = ((r[rA] if rA else 0) + simm) & M32
            for i in range(rD, 32):
                r[i] = bus.rd32(ea); ea += 4
            return pc + 4
        return f
    if op == 47:                                                   # stmw
        def f(pc):
            ea = ((r[rA] if rA else 0) + simm) & M32
            for i in range(rD, 32):
                bus.wr32(ea, r[i]); ea += 4
            return pc + 4
        return f
    if op == 31:
        return _op31(cpu, ins, rD, rA, rB, rc) or ill
    if op in (59, 63):
        return _fp(cpu, ins, op, rD, rA, rB, rc) or ill
    if op == 3:                                                    # twi
        return ill
    if op == 17:                                                   # sc
        return lambda pc: cpu.exception(V_SC, pc + 4)
    return ill


def _bc(cpu, bo, bi, target, lk, read_first=False):
    dec = not bo & 4; ctr_z = (bo >> 1) & 1
    no_cond = bo & 16; want = (bo >> 3) & 1; bit = 31 - bi
    def f(pc):
        t = target(pc)
        if dec:
            cpu.ctr = (cpu.ctr - 1) & M32
            if (cpu.ctr == 0) != ctr_z:
                if lk: cpu.lr = pc + 4
                return pc + 4
        if not no_cond and ((cpu.cr >> bit) & 1) != want:
            if lk: cpu.lr = pc + 4
            return pc + 4
        if lk: cpu.lr = pc + 4
        return t
    return f


def _ldst(cpu, op, rD, rA, simm):
    r = cpu.r; bus = cpu.bus
    upd = op & 1 and op < 48 or op in (49, 51, 53, 55)
    def ea(): return ((r[rA] if rA else 0) + simm) & M32
    if op in (32, 33):
        def f(pc):
            a = ea(); r[rD] = bus.rd32(a)
            if upd: r[rA] = a
            return pc + 4
    elif op in (34, 35):
        def f(pc):
            a = ea(); r[rD] = bus.rd8(a)
            if upd: r[rA] = a
            return pc + 4
    elif op in (40, 41):
        def f(pc):
            a = ea(); r[rD] = bus.rd16(a)
            if upd: r[rA] = a
            return pc + 4
    elif op in (42, 43):
        def f(pc):
            a = ea(); v = bus.rd16(a); r[rD] = (v - 0x10000) & M32 if v & 0x8000 else v
            if upd: r[rA] = a
            return pc + 4
    elif op in (36, 37):
        def f(pc):
            a = ea(); bus.wr32(a, r[rD])
            if upd: r[rA] = a
            return pc + 4
    elif op in (38, 39):
        def f(pc):
            a = ea(); bus.wr8(a, r[rD] & 0xFF)
            if upd: r[rA] = a
            return pc + 4
    elif op in (44, 45):
        def f(pc):
            a = ea(); bus.wr16(a, r[rD] & 0xFFFF)
            if upd: r[rA] = a
            return pc + 4
    else:                                                          # FP loads/stores 48-55
        fr = cpu.f
        def f(pc):
            if not cpu.msr & FP: return cpu.exception(V_FPUNAVAIL, pc)
            a = ea()
            if op in (48, 49): fr[rD] = d_bits(_F.unpack(_I.pack(bus.rd32(a)))[0])
            elif op in (50, 51): fr[rD] = (bus.rd32(a) << 32) | bus.rd32(a + 4)
            elif op in (52, 53): bus.wr32(a, _I.unpack(_F.pack(to_single(bits_d(fr[rD]))))[0])
            else: bus.wr32(a, fr[rD] >> 32); bus.wr32(a + 4, fr[rD] & M32)
            if upd: r[rA] = a
            return pc + 4
    return f


def _op31(cpu, ins, rD, rA, rB, rc):
    r = cpu.r; bus = cpu.bus
    xo = (ins >> 1) & 0x3FF; oe = xo & 0x200; xo9 = xo & 0x1FF

    def ov(flag):
        if flag: cpu.xer |= OV | SO
        else: cpu.xer &= ~OV & M32

    def carry(t):
        cpu.xer = (cpu.xer | CA) if t > M32 else (cpu.xer & ~CA & M32)

    def fin(pc, v):
        if rc: cpu.setcr0(v)
        return pc + 4

    # ---- XO-form arithmetic (rD, rA, rB) ----
    if xo9 in (266, 10, 138, 202, 234, 40, 8, 136, 200, 232, 104, 235, 491, 459, 75, 11):
        def addlike(a, b, cin, setca):
            def f(pc):
                A = a(); B = b(); t = A + B + cin()
                v = t & M32; r[rD] = v
                if setca: carry(t)
                if oe: ov(((A ^ v) & (B ^ v)) & 0x80000000)
                return fin(pc, v)
            return f
        RA = lambda: r[rA]; RB = lambda: r[rB]; NRA = lambda: ~r[rA] & M32
        Z = lambda: 0; ONE = lambda: 1; CIN = lambda: 1 if cpu.xer & CA else 0; MONE = lambda: M32
        if xo9 == 266: return addlike(RA, RB, Z, False)          # add
        if xo9 == 10: return addlike(RA, RB, Z, True)            # addc
        if xo9 == 138: return addlike(RA, RB, CIN, True)         # adde
        if xo9 == 202: return addlike(RA, Z, CIN, True)          # addze
        if xo9 == 234: return addlike(RA, MONE, CIN, True)       # addme
        if xo9 == 40: return addlike(NRA, RB, ONE, False)        # subf
        if xo9 == 8: return addlike(NRA, RB, ONE, True)          # subfc
        if xo9 == 136: return addlike(NRA, RB, CIN, True)        # subfe
        if xo9 == 200: return addlike(NRA, Z, CIN, True)         # subfze
        if xo9 == 232: return addlike(NRA, MONE, CIN, True)      # subfme
        if xo9 == 104:                                           # neg
            def f(pc):
                v = (-r[rA]) & M32; r[rD] = v
                if oe: ov(r[rA] == 0x80000000)
                return fin(pc, v)
            return f
        if xo9 == 235:                                           # mullw
            def f(pc):
                p = s32(r[rA]) * s32(r[rB]); v = p & M32; r[rD] = v
                if oe: ov(not -0x80000000 <= p <= 0x7FFFFFFF)
                return fin(pc, v)
            return f
        if xo9 == 75:                                            # mulhw
            def f(pc): v = ((s32(r[rA]) * s32(r[rB])) >> 32) & M32; r[rD] = v; return fin(pc, v)
            return f
        if xo9 == 11:                                            # mulhwu
            def f(pc): v = (r[rA] * r[rB]) >> 32; r[rD] = v; return fin(pc, v)
            return f
        if xo9 == 491:                                           # divw
            def f(pc):
                a, b = s32(r[rA]), s32(r[rB])
                bad = b == 0 or (a == -0x80000000 and b == -1)
                if bad:
                    # undefined in the architecture; we return 0 for a >= 0, -1 for a < 0
                    v = M32 if a < 0 else 0
                else:
                    q = abs(a) // abs(b)
                    v = (q if (a < 0) == (b < 0) else -q) & M32
                r[rD] = v
                if oe: ov(bad)
                return fin(pc, v)
            return f
        if xo9 == 459:                                           # divwu
            def f(pc):
                b = r[rB]; v = r[rA] // b if b else 0; r[rD] = v
                if oe: ov(b == 0)
                return fin(pc, v)
            return f

    # ---- X-form logical, rS = rD field, result to rA ----
    logic = {28: lambda s, b: s & b, 60: lambda s, b: s & ~b & M32, 444: lambda s, b: s | b,
             412: lambda s, b: (s | ~b) & M32, 316: lambda s, b: s ^ b, 124: lambda s, b: ~(s | b) & M32,
             476: lambda s, b: ~(s & b) & M32, 284: lambda s, b: ~(s ^ b) & M32}
    if xo in logic:
        g = logic[xo]
        if xo == 444 and rD == rB and not rc:                    # mr
            def f(pc): r[rA] = r[rD]; return pc + 4
            return f
        def f(pc): v = g(r[rD], r[rB]); r[rA] = v; return fin(pc, v)
        return f
    if xo == 24:                                                 # slw
        def f(pc):
            n = r[rB] & 63; v = (r[rD] << n) & M32 if n < 32 else 0; r[rA] = v; return fin(pc, v)
        return f
    if xo == 536:                                                # srw
        def f(pc):
            n = r[rB] & 63; v = r[rD] >> n if n < 32 else 0; r[rA] = v; return fin(pc, v)
        return f
    if xo in (792, 824):                                         # sraw srawi
        def f(pc):
            n = (r[rB] & 63) if xo == 792 else rB
            s = s32(r[rD])
            if n >= 32:
                v = M32 if s < 0 else 0; lost = s < 0 and r[rD] != 0
            else:
                v = (s >> n) & M32; lost = s < 0 and (r[rD] & ((1 << n) - 1)) != 0
            cpu.xer = (cpu.xer | CA) if lost else (cpu.xer & ~CA & M32)
            r[rA] = v; return fin(pc, v)
        return f
    if xo == 26:                                                 # cntlzw
        def f(pc): v = 32 - r[rD].bit_length(); r[rA] = v; return fin(pc, v)
        return f
    if xo in (922, 954):                                         # extsh extsb
        sb = 0x8000 if xo == 922 else 0x80; mk = sb * 2 - 1
        def f(pc):
            x = r[rD] & mk; v = (x - 2 * sb) & M32 if x & sb else x; r[rA] = v; return fin(pc, v)
        return f
    if xo in (0, 32):                                            # cmp cmpl
        bf = rD >> 2
        if xo == 0:
            def f(pc): cpu.cmp_field(bf, s32(r[rA]), s32(r[rB])); return pc + 4
        else:
            def f(pc): cpu.cmp_field(bf, r[rA], r[rB]); return pc + 4
        return f

    # ---- indexed loads / stores ----
    idx = {23: ('l', 4, 0), 55: ('l', 4, 1), 87: ('l', 1, 0), 119: ('l', 1, 1), 279: ('l', 2, 0),
           311: ('l', 2, 1), 343: ('la', 2, 0), 375: ('la', 2, 1), 151: ('s', 4, 0), 183: ('s', 4, 1),
           215: ('s', 1, 0), 247: ('s', 1, 1), 407: ('s', 2, 0), 439: ('s', 2, 1),
           534: ('lbr', 4, 0), 790: ('lbr', 2, 0), 662: ('sbr', 4, 0), 918: ('sbr', 2, 0)}
    if xo in idx:
        kind, size, upd = idx[xo]
        rd = {4: bus.rd32, 2: bus.rd16, 1: bus.rd8}[size]
        wr = {4: bus.wr32, 2: bus.wr16, 1: bus.wr8}[size]
        def f(pc):
            a = ((r[rA] if rA else 0) + r[rB]) & M32
            if kind == 'l': r[rD] = rd(a)
            elif kind == 'la':
                v = rd(a); r[rD] = (v - 0x10000) & M32 if v & 0x8000 else v
            elif kind == 's': wr(a, r[rD] & ((1 << (8 * size)) - 1))
            elif kind == 'lbr': r[rD] = int.from_bytes(rd(a).to_bytes(size, 'big'), 'little')
            else: wr(a, int.from_bytes((r[rD] & ((1 << (8 * size)) - 1)).to_bytes(size, 'big'), 'little'))
            if upd: r[rA] = a
            return pc + 4
        return f
    if xo in (535, 567, 599, 631, 663, 695, 727, 759, 983):     # FP indexed
        fr = cpu.f
        def f(pc):
            if not cpu.msr & FP: return cpu.exception(V_FPUNAVAIL, pc)
            a = ((r[rA] if rA else 0) + r[rB]) & M32
            if xo in (535, 567): fr[rD] = d_bits(_F.unpack(_I.pack(bus.rd32(a)))[0])
            elif xo in (599, 631): fr[rD] = (bus.rd32(a) << 32) | bus.rd32(a + 4)
            elif xo in (663, 695): bus.wr32(a, _I.unpack(_F.pack(to_single(bits_d(fr[rD]))))[0])
            elif xo in (727, 759): bus.wr32(a, fr[rD] >> 32); bus.wr32(a + 4, fr[rD] & M32)
            else: bus.wr32(a, fr[rD] & M32)                     # stfiwx
            if xo in (567, 631, 695, 759): r[rA] = a
            return pc + 4
        return f
    if xo in (597, 725):                                         # lswi stswi
        nb = rB or 32
        def f(pc):
            a = r[rA] if rA else 0; reg = rD - 1; n = nb; i = 0
            while n:
                if i == 0:
                    reg = (reg + 1) & 31
                    if xo == 597: r[reg] = 0
                sh = 24 - 8 * i
                if xo == 597: r[reg] |= bus.rd8(a) << sh
                else: bus.wr8(a, (r[reg] >> sh) & 0xFF)
                a = (a + 1) & M32; n -= 1; i = (i + 1) & 3
            return pc + 4
        return f

    # ---- system ----
    if xo == 339:                                                # mfspr
        n = ((rB << 5) | rA)
        def f(pc): cpu.pc = pc; r[rD] = cpu.mfspr(n); return pc + 4
        return f
    if xo == 467:                                                # mtspr
        n = ((rB << 5) | rA)
        def f(pc): cpu.pc = pc; cpu.mtspr(n, r[rD]); return pc + 4
        return f
    if xo == 371:                                                # mftb
        n = ((rB << 5) | rA)
        def f(pc): t = cpu.tb(); r[rD] = (t >> 32) if n == 269 else t & M32; return pc + 4
        return f
    if xo == 83:                                                 # mfmsr
        def f(pc): r[rD] = cpu.msr; return pc + 4
        return f
    if xo == 146:                                                # mtmsr
        def f(pc): cpu.msr = r[rD] & 0xFFFF; return pc + 4
        return f
    if xo == 19:                                                 # mfcr
        def f(pc): r[rD] = cpu.cr; return pc + 4
        return f
    if xo == 144:                                                # mtcrf
        fxm = (ins >> 12) & 0xFF
        m = 0
        for i in range(8):
            if fxm & (0x80 >> i): m |= 0xF << (28 - 4 * i)
        def f(pc): cpu.cr = (cpu.cr & ~m & M32) | (r[rD] & m); return pc + 4
        return f
    if xo == 512:                                                # mcrxr
        bf = rD >> 2; sh = 28 - 4 * bf
        def f(pc):
            cpu.cr = (cpu.cr & ~(0xF << sh) & M32) | ((cpu.xer >> 28) << sh)
            cpu.xer &= 0x0FFFFFFF; return pc + 4
        return f
    if xo in (598, 854, 982, 86, 54, 278, 246, 470, 1014):       # sync eieio icbi dcbf dcbst dcbt dcbtst dcbi dcbz
        return lambda pc: pc + 4
    return None


def _fp(cpu, ins, op, rD, rA, rB, rc):
    fr = cpu.f; rC = (ins >> 6) & 31
    xo5 = (ins >> 1) & 31; xo = (ins >> 1) & 0x3FF
    single = op == 59
    D = bits_d

    def setfr(pc, v):
        if single: v = to_single(v)
        fr[rD] = d_bits(v)
        if rc: cpu.cr = (cpu.cr & 0xF0FFFFFF) | (((cpu.fpscr >> 28) & 0xF) << 24)
        return pc + 4

    def guard(g):
        def f(pc):
            if not cpu.msr & FP: return cpu.exception(V_FPUNAVAIL, pc)
            return g(pc)
        return f

    arith = {21: lambda: D(fr[rA]) + D(fr[rB]), 20: lambda: D(fr[rA]) - D(fr[rB]),
             25: lambda: D(fr[rA]) * D(fr[rC]), 18: lambda: fdiv(D(fr[rA]), D(fr[rB])),
             29: lambda: D(fr[rA]) * D(fr[rC]) + D(fr[rB]), 28: lambda: D(fr[rA]) * D(fr[rC]) - D(fr[rB]),
             31: lambda: -(D(fr[rA]) * D(fr[rC]) + D(fr[rB])), 30: lambda: -(D(fr[rA]) * D(fr[rC]) - D(fr[rB])),
             23: lambda: D(fr[rC]) if D(fr[rA]) >= 0 else D(fr[rB])}
    if xo5 in arith and (xo5 != 23 or not single):
        g = arith[xo5]
        return guard(lambda pc: setfr(pc, g()))
    if single:
        return None
    if xo in (0, 32):                                            # fcmpu fcmpo
        bf = rD >> 2; sh = 28 - 4 * bf
        def g(pc):
            a, b = D(fr[rA]), D(fr[rB])
            c = 1 if (a != a or b != b) else (8 if a < b else (4 if a > b else 2))
            cpu.cr = (cpu.cr & ~(0xF << sh) & M32) | (c << sh)
            cpu.fpscr = (cpu.fpscr & ~0xF000) | (c << 12); return pc + 4
        return guard(g)
    if xo == 12:                                                 # frsp
        return guard(lambda pc: setfr(pc, to_single(D(fr[rB]))))
    if xo in (14, 15):                                           # fctiw fctiwz
        def g(pc):
            x = D(fr[rB])
            if x != x: v = 0x80000000
            elif x >= 2147483647.5 if xo == 14 else x >= 2147483648.0: v = 0x7FFFFFFF
            elif x < -2147483648.0: v = 0x80000000
            else:
                if xo == 15: i = math.trunc(x)
                else:
                    rn = cpu.fpscr & 3
                    i = (round(x), math.trunc(x), math.ceil(x), math.floor(x))[rn]
                v = max(-0x80000000, min(0x7FFFFFFF, i)) & M32
            fr[rD] = 0xFFF8000000000000 | v; return pc + 4
        return guard(g)
    moves = {72: lambda b: b, 40: lambda b: b ^ 0x8000000000000000, 264: lambda b: b & 0x7FFFFFFFFFFFFFFF,
             136: lambda b: b | 0x8000000000000000}
    if xo in moves:
        g = moves[xo]
        def h(pc):
            fr[rD] = g(fr[rB])
            if rc: cpu.cr = (cpu.cr & 0xF0FFFFFF) | (((cpu.fpscr >> 28) & 0xF) << 24)
            return pc + 4
        return guard(h)
    if xo == 583:                                                # mffs
        return guard(lambda pc: (fr.__setitem__(rD, 0xFFF8000000000000 | cpu.fpscr), pc + 4)[1])
    if xo in (38, 70):                                           # mtfsb1 mtfsb0
        bit = 1 << (31 - rD)
        def g(pc):
            cpu.fpscr = (cpu.fpscr | bit) if xo == 38 else (cpu.fpscr & ~bit & M32); return pc + 4
        return guard(g)
    if xo == 134:                                                # mtfsfi
        bf = rD >> 2; imm = (ins >> 12) & 0xF; sh = 28 - 4 * bf
        def g(pc): cpu.fpscr = (cpu.fpscr & ~(0xF << sh) & M32) | (imm << sh); return pc + 4
        return guard(g)
    if xo == 711:                                                # mtfsf
        flm = (ins >> 17) & 0xFF; m = 0
        for i in range(8):
            if flm & (0x80 >> i): m |= 0xF << (28 - 4 * i)
        def g(pc): cpu.fpscr = (cpu.fpscr & ~m & M32) | (fr[rB] & m); return pc + 4
        return guard(g)
    return None
