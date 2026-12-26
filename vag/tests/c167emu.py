"""C167 core for running real firmware routines off the car. Semantics from the Infineon C166 Family
Instruction Set Manual (c166ism.pdf): flags N C V Z E, condition codes, DPP/EXTP/EXTS/EXTR addressing.
Encodings follow me7suite.c166dis (checked against Infineon's driver source). Unknown opcode -> error.
Peripherals: hook(addr, read_fn, write_fn) on physical addresses. ZEROS/ONES built in."""

MASK = {8: 0xFF, 16: 0xFFFF}


class Stop(Exception):
    pass


HOST_IP, HOST_CSP = 0xDEAD, 0xBEEF             # host-call return marker on the stack (an odd IP never occurs in real code)


class Stack:
    """The system stack, kept where the C167 keeps it: IRAM at SP (UM 4.6). Words pushed go to --SP, pops read SP++.
    List-like for the harness code (append, +=, pop, len, iter). Overflow/underflow against STKOV/STKUN raise the
    class A traps after the instruction (UM 5.9)."""
    def __init__(self, e): self.e = e
    def _sp(self): return self.e.m[0xFE12] | self.e.m[0xFE13] << 8
    def _setsp(self, v): self.e.m[0xFE12:0xFE14] = (v & 0xFFFF).to_bytes(2, 'little')
    def append(self, v):
        e = self.e
        v = HOST_IP if v == 'host-ip' else HOST_CSP if v == 'host-csp' else v
        sp = (self._sp() - 2) & 0xFFFF; self._setsp(sp); e.wr16(sp, v)
        if not e.in_trap and sp < (e.m[0xFE14] | e.m[0xFE15] << 8): e.pend_trap |= 0x4000
    def __iadd__(self, vals):
        for v in vals: self.append(v)
        return self
    def pop(self):
        e = self.e; sp = self._sp(); v = e.rd16(sp); self._setsp(sp + 2)
        if ((sp + 2) & 0xFFFF) > (e.m[0xFE16] | e.m[0xFE17] << 8): e.pend_trap |= 0x2000
        return v
    def words(self):
        e = self.e; sp, un = self._sp(), e.m[0xFE16] | e.m[0xFE17] << 8
        return [e.rd16(a) for a in range(un - 2, sp - 2, -2)] if sp <= un else []
    def __len__(self): return len(self.words())
    def __iter__(self): return iter(self.words())


class C167:
    def __init__(self, flash=None, base=0x800000):
        self.m = bytearray(1 << 24)
        if flash:
            self.m[base:base + len(flash)] = flash
        self.r = [0] * 16
        self.N = self.C = self.V = self.Z = self.E = 0
        self.in_trap = False; self.pend_trap = 0
        self.m[0xFE12:0xFE18] = bytes.fromhex('00fc00fa00fc')   # SP FC00, STKOV FA00, STKUN FC00 (reset values, UM table 4-?)
        self._stack = Stack(self)
        self.hr, self.hw = {}, {}         # physical address -> fn
        self.ext = None; self.extn = 0; self.esfr = 0; self.atomn = 0
        self.m[0xFF1E] = self.m[0xFF1F] = 0xFF            # ONES (ZEROS stays 0)
        self.m[0xFE10:0xFE12] = b'\x00\xfc'                 # CP reset value FC00h (UM): R0-R15 live in IRAM at CP
        self.hw[0xFE10] = self._set_cp

        self.steps = 0

    @property
    def st(self): return self._stack

    @st.setter
    def st(self, vals):
        """fresh stack (harness): SP back to STKUN, then push vals"""
        if vals is self._stack: return                  # 'e.st += [...]' already pushed
        un = self.m[0xFE16] | self.m[0xFE17] << 8 or 0xFC00
        self.m[0xFE12:0xFE14] = un.to_bytes(2, 'little')
        for v in vals: self._stack.append(v)

    def _set_cp(self, v):
        """writing CP switches register banks: store R0-R15 at the old CP, load them from the new one"""
        old = self.m[0xFE10] | self.m[0xFE11] << 8
        for i in range(16):
            self.m[old + 2 * i:old + 2 * i + 2] = self.r[i].to_bytes(2, 'little')
        v &= 0xFFFE
        self.m[0xFE10:0xFE12] = v.to_bytes(2, 'little')
        self.r = [self.m[v + 2 * i] | self.m[v + 2 * i + 1] << 8 for i in range(16)]

    # ---------- memory
    def hook(self, a, rd=None, wr=None):
        if rd: self.hr[a] = rd
        if wr: self.hw[a] = wr

    # the GPRs R0-R15 ARE the 32 bytes of IRAM at CP (UM 4.4): memory accesses there go to the register file
    def _gpr(self, p):
        cp = self.m[0xFE10] | self.m[0xFE11] << 8
        return (p - cp) >> 1 if 0 <= p - cp < 32 else None

    def rd16(self, p):
        p &= ~1
        if 0xF600 <= p < 0xFE00:
            g = self._gpr(p)
            if g is not None: return self.r[g]
        return self.hr[p]() if p in self.hr else self.m[p] | self.m[p + 1] << 8

    def rd8(self, p):
        if 0xF600 <= p < 0xFE00:
            g = self._gpr(p & ~1)
            if g is not None: return self.r[g] >> (8 * (p & 1)) & 0xFF
        if p & ~1 in self.hr:
            return (self.hr[p & ~1]() >> (8 * (p & 1))) & 0xFF
        return self.m[p]

    def wr16(self, p, v):
        p &= ~1
        if 0xF600 <= p < 0xFE00:
            g = self._gpr(p)
            if g is not None: self.r[g] = v & 0xFFFF; return
        if p in (0xFF1C, 0xFF1E): return
        if p in self.hw: self.hw[p](v & 0xFFFF); return
        self.m[p], self.m[p + 1] = v & 0xFF, (v >> 8) & 0xFF

    def wr8(self, p, v):
        if 0xF600 <= p < 0xFE00:
            g = self._gpr(p & ~1)
            if g is not None:
                self.r[g] = self.r[g] & 0xFF00 | v & 0xFF if not p & 1 else self.r[g] & 0xFF | (v & 0xFF) << 8; return
        if p & ~1 in self.hw or p & ~1 in (0xFF1C, 0xFF1E):
            w = self.rd16(p & ~1)
            w = (w & 0xFF00) | v if not p & 1 else (w & 0xFF) | v << 8
            self.wr16(p & ~1, w); return
        self.m[p] = v & 0xFF

    def phys(self, a):                    # 16-bit data address -> 24-bit
        a &= 0xFFFF
        if self.ext:
            k, v = self.ext
            return (v << 14 | a & 0x3FFF) if k == 'P' else (v << 16 | a)
        return (self.rd16(0xFE00 + 2 * (a >> 14)) & 0x3FF) << 14 | a & 0x3FFF

    def ld(self, a, w): return self.rd16(self.phys(a)) if w == 16 else self.rd8(self.phys(a))
    def sto(self, a, v, w): (self.wr16 if w == 16 else self.wr8)(self.phys(a), v)

    # ---------- registers (8-bit 'reg' field, 'bitoff' field)
    def gb(self, n): return (self.r[n >> 1] >> (8 * (n & 1))) & 0xFF
    def sb(self, n, v):
        k = n >> 1
        self.r[k] = (self.r[k] & 0xFF00) | (v & 0xFF) if not n & 1 else (self.r[k] & 0xFF) | (v & 0xFF) << 8

    def rget(self, x, w=16):
        if x >= 0xF0: return self.r[x & 15] if w == 16 else self.gb(x & 15)
        p = (0xF000 if self.esfr else 0xFE00) + 2 * x
        return self.rd16(p) if w == 16 else self.rd8(p)

    def rset(self, x, v, w=16):
        if x >= 0xF0:
            if w == 16: self.r[x & 15] = v & 0xFFFF
            else: self.sb(x & 15, v)
            return
        p = (0xF000 if self.esfr else 0xFE00) + 2 * x
        (self.wr16 if w == 16 else self.wr8)(p, v)

    def bget(self, q):
        if q >= 0xF0: return self.r[q & 15]
        return self.rd16(0xFD00 + 2 * q if q < 0x80 else (0xF100 if self.esfr else 0xFF00) + 2 * (q - 0x80))

    def bset(self, q, v):
        if q >= 0xF0: self.r[q & 15] = v & 0xFFFF; return
        self.wr16(0xFD00 + 2 * q if q < 0x80 else (0xF100 if self.esfr else 0xFF00) + 2 * (q - 0x80), v)

    # ---------- flags / ALU
    def nz(self, v, w):
        v &= MASK[w]; self.Z = int(v == 0); self.N = v >> (w - 1); return v

    def alu(self, k, a, b, w):            # k: 0 ADD 1 ADDC 2 SUB 3 SUBC 4 CMP 5 XOR 6 AND 7 OR
        mk, sg = MASK[w], 1 << (w - 1)
        self.E = int(b & mk == sg)
        z0 = self.Z
        if k in (0, 1):
            res = a + b + (self.C if k == 1 else 0)
            self.C = int(res > mk); self.V = int(bool(~(a ^ b) & (a ^ res) & sg))
        elif k in (2, 3, 4):
            c = self.C if k == 3 else 0
            res = a - b - c
            self.C = int(res < 0); self.V = int(bool((a ^ b) & (a ^ res) & sg))
        else:
            res = (a ^ b, a & b, a | b)[k - 5]; self.C = self.V = 0
        res = self.nz(res, w)
        if k in (1, 3): self.Z &= z0
        return res

    def cc(self, c):
        nv = self.N ^ self.V
        return (1, not self.Z and not self.E, self.Z, not self.Z, self.V, not self.V, self.N, not self.N,
                self.C, not self.C, not (nv or self.Z), nv or self.Z, nv, not nv,
                not (self.C or self.Z), self.C or self.Z)[c]

    def movf(self, v, w):
        self.E = int(v & MASK[w] == 1 << (w - 1)); return self.nz(v, w)

    # ---------- run
    def call(self, addr, limit=2_000_000):
        """CALLS addr from the host; returns when the routine RETS back."""
        self.st += ['host-csp', 'host-ip']
        self.pc = addr
        while True:
            if self.pc in self.stubs:
                self.stubs[self.pc](self)
                self.pc = self._ret(True)
            else:
                self.step()
            if self.pc == 'host':
                return self.r[4]
            self.steps += 1
            if self.steps > limit:
                raise Stop('step limit')

    stubs = {}
    idle = False

    def trap(self, t, ret):
        """enter trap/interrupt t: push PSW, CSP, IP (segmented, SYSCON SGTDIS=0), CSP=0, IP=4*t"""
        self.in_trap = True
        self.st += [self.rd16(0xFF10), ret >> 16, ret & 0xFFFF]
        self.in_trap = False
        self.ext = None; self.extn = 0; self.esfr = 0; self.atomn = 0
        self.pc = t * 4

    def hw_trap(self, flag, t):
        """hardware trap (UM 5.9): flag in TFR (0xFFAC), PSW/CSP/IP pushed, CPU level 15"""
        tfr = self.m[0xFFAC] | self.m[0xFFAD] << 8 | flag
        self.m[0xFFAC:0xFFAE] = tfr.to_bytes(2, 'little')
        psw = self.rd16(0xFF10)
        self.trap(t, self.pc)
        self.wr16(0xFF10, psw & 0x0FFF | 0xF000)

    def _ret(self, seg):
        ip = self.st.pop()
        if ip == HOST_IP:
            self.st.pop(); return 'host'
        return ((self.st.pop() & 0xFF) << 16 | ip) if seg else (self.pc & 0xFF0000 | ip)

    def step(self):
        pc = self.pc
        b = self.m[pc:pc + 4]
        op, x = b[0], b[1]; n, m = x >> 4, x & 15
        i16 = b[2] | b[3] << 8
        nxt = pc + 2
        esfr_now = self.esfr
        row, col = op >> 4, op & 15
        r = self.r
        L = 2
        if op < 0x80 and col <= 9 and op & 0x0F not in (0x0C,):
            w = 8 if col & 1 else 16; k = row
            if col <= 1:
                a, s = (r[n], r[m]) if w == 16 else (self.gb(n), self.gb(m))
                v = self.alu(k, a, s, w)
                if k != 4: (r.__setitem__(n, v) if w == 16 else self.sb(n, v))
            elif col <= 3:
                L = 4; v = self.alu(k, self.rget(x, w), self.ld(i16, w), w)
                if k != 4: self.rset(x, v, w)
            elif col <= 5:
                if k == 4: raise Stop(f'undefined opcode {op:02X} at {pc:06X} (no CMP mem, reg: ISM opcode table)')
                L = 4; v = self.alu(k, self.ld(i16, w), self.rget(x, w), w)
                if k != 4: self.sto(i16, v, w)
            elif col == 6:
                L = 4; v = self.alu(k, self.rget(x), i16, 16)
                if k != 4: self.rset(x, v)
            elif col == 7:
                L = 4; v = self.alu(k, self.rget(x, 8), b[2], 8)
                if k != 4: self.rset(x, v, 8)
            else:
                if not m & 8: s = m & 7
                else:
                    s = self.ld(r[m & 3], w)
                    if m & 4: r[m & 3] = (r[m & 3] + w // 8) & 0xFFFF
                a = r[n] if w == 16 else self.gb(n)
                v = self.alu(k, a, s, w)
                if k != 4: (r.__setitem__(n, v) if w == 16 else self.sb(n, v))
        elif col == 0xD:                                                   # JMPR cc
            if self.cc(row): nxt += 2 * (x - 256 if x > 127 else x)
        elif col in (0xE, 0xF):                                            # BCLR/BSET bitoff.row
            v = self.bget(x); old = (v >> row) & 1
            self.N, self.Z, self.C, self.V, self.E = old, int(not old), 0, 0, 0
            self.bset(x, v | 1 << row if col == 0xF else v & ~(1 << row))
        elif op in (0x0C, 0x1C, 0x2C, 0x3C, 0x4C, 0x5C, 0x6C, 0x7C, 0xAC, 0xBC):
            kind = op & 0xEF
            d, k = (n, r[m] & 15) if not op & 0x10 else (m, n)
            v = r[d]; c = 0; vf = 0
            if k:
                if kind in (0x6C, 0xAC, 0x2C):        # right: V = a 1 passed through C and was lost (ISM SHR/ASHR/ROR)
                    vf = int(bool(v & ((1 << (k - 1)) - 1)))
                if kind == 0x4C: c = (v >> (16 - k)) & 1; v = (v << k) & 0xFFFF
                elif kind == 0x6C: c = (v >> (k - 1)) & 1; v >>= k
                elif kind == 0xAC: c = (v >> (k - 1)) & 1; v = ((v - 0x10000 if v & 0x8000 else v) >> k) & 0xFFFF
                elif kind == 0x0C: v = ((v << k) | (v >> (16 - k))) & 0xFFFF; c = v & 1
                elif kind == 0x2C: v = ((v >> k) | (v << (16 - k))) & 0xFFFF; c = v >> 15
            r[d] = self.nz(v, 16); self.C, self.V, self.E = c, vf, 0
        else:
            L = self.misc(op, x, n, m, b, i16, pc)
            if L is None: return
        if self.atomn and op != 0xD1:
            self.atomn -= 1
        if self.extn and op not in (0xD1, 0xDC, 0xD7):
            self.extn -= 1
            if not self.extn: self.ext = None; self.esfr = 0
        if isinstance(L, tuple): self.pc = L[1]
        else: self.pc = pc + L if col != 0xD else nxt
        if self.pend_trap:                        # class A: overflow before underflow (UM table 5-2)
            f, self.pend_trap = self.pend_trap, 0
            self.hw_trap(f & 0x4000 or 0x2000, 4 if f & 0x4000 else 6)

    def misc(self, op, x, n, m, b, i16, pc):
        r = self.r
        rel4 = pc + 4 + 2 * (b[2] - 256 if b[2] > 127 else b[2])
        W = lambda a: self.ld(a, 16); B = lambda a: self.ld(a, 8)
        if op == 0xE6: self.rset(x, self.movf(i16, 16)); return 4
        if op == 0xE7: self.rset(x, self.movf(b[2], 8), 8); return 4
        if op == 0xE0: r[m] = self.movf(n, 16); return 2
        if op == 0xE1: self.sb(m, self.movf(n, 8)); return 2
        if op == 0xF0: r[n] = self.movf(r[m], 16); return 2
        if op == 0xF1: self.sb(n, self.movf(self.gb(m), 8)); return 2
        if op == 0xF2: self.rset(x, self.movf(W(i16), 16)); return 4
        if op == 0xF3: self.rset(x, self.movf(B(i16), 8), 8); return 4
        if op == 0xF6: self.sto(i16, self.movf(self.rget(x), 16), 16); return 4
        if op == 0xF7: self.sto(i16, self.movf(self.rget(x, 8), 8), 8); return 4
        if op in (0xC0, 0xD0):
            v = self.gb(n); v = v | 0xFF00 if op == 0xD0 and v & 0x80 else v
            r[m] = self.movf(v, 16); return 2
        if op in (0xC2, 0xD2):
            v = B(i16); v = v | 0xFF00 if op == 0xD2 and v & 0x80 else v
            self.rset(x, self.movf(v, 16)); return 4
        if op in (0xC5, 0xD5):
            v = self.rget(x, 8); v = v | 0xFF00 if op == 0xD5 and v & 0x80 else v
            self.sto(i16, self.movf(v, 16), 16); return 4
        if op in (0x88, 0x89):
            w = 16 if op == 0x88 else 8; r[m] = (r[m] - w // 8) & 0xFFFF
            self.sto(r[m], self.movf(r[n] if w == 16 else self.gb(n), w), w); return 2
        if op in (0x98, 0x99):
            w = 16 if op == 0x98 else 8; v = self.movf(self.ld(r[m], w), w)
            r[m] = (r[m] + w // 8) & 0xFFFF
            if w == 16: r[n] = v
            else: self.sb(n, v)
            return 2
        if op in (0xA8, 0xA9):
            w = 16 if op == 0xA8 else 8; v = self.movf(self.ld(r[m], w), w)
            (r.__setitem__(n, v) if w == 16 else self.sb(n, v)); return 2
        if op in (0xB8, 0xB9):
            w = 16 if op == 0xB8 else 8; self.sto(r[m], self.movf(r[n] if w == 16 else self.gb(n), w), w); return 2
        if op in (0xC8, 0xC9, 0xD8, 0xD9, 0xE8, 0xE9):
            w = 16 if not op & 1 else 8
            self.sto(r[n], self.movf(self.ld(r[m], w), w), w)
            if op in (0xD8, 0xD9): r[n] = (r[n] + w // 8) & 0xFFFF
            if op in (0xE8, 0xE9): r[m] = (r[m] + w // 8) & 0xFFFF
            return 2
        if op in (0xC4, 0xE4): self.sto(r[m] + i16, self.movf(r[n] if op == 0xC4 else self.gb(n), 16 if op == 0xC4 else 8), 16 if op == 0xC4 else 8); return 4
        if op == 0xD4: r[n] = self.movf(W(r[m] + i16), 16); return 4
        if op == 0xF4: self.sb(n, self.movf(B(r[m] + i16), 8)); return 4
        if op in (0x84, 0xA4): w = 16 if op == 0x84 else 8; self.sto(r[m], self.movf(self.ld(i16, w), w), w); return 4
        if op in (0x94, 0xB4): w = 16 if op == 0x94 else 8; self.sto(i16, self.movf(self.ld(r[m], w), w), w); return 4
        if op in (0xEA, 0xCA):
            if self.cc(n):
                if op == 0xCA: self.st.append(pc + 4 & 0xFFFF)
                return ('j', pc & 0xFF0000 | i16)
            return 4
        if op in (0xFA, 0xDA):
            if op == 0xDA: self.st += [pc >> 16, pc + 4 & 0xFFFF]
            return ('j', x << 16 | i16)
        if op == 0xBB: self.st.append(pc + 2 & 0xFFFF); return ('j', pc + 2 + 2 * (x - 256 if x > 127 else x))
        if op in (0x9C, 0xAB):
            if self.cc(n):
                if op == 0xAB: self.st.append(pc + 2 & 0xFFFF)
                return ('j', pc & 0xFF0000 | r[m])
            return 2
        if op in (0xCB, 0xDB):
            t = self._ret(op == 0xDB)
            if t == 'host': self.pc = 'host'; return None
            return ('j', t)
        if op == 0xEB:
            t = self._ret(False); self.rset(x, self.movf(self.st.pop(), 16)); return ('j', t)
        if op == 0xEC: self.st.append(self.movf(self.rget(x), 16)); return 2
        if op == 0xFC: self.rset(x, self.movf(self.st.pop(), 16)); return 2
        if op in (0xC6, 0xD6): self.st.append(self.rget(x)); self.rset(x, i16 if op == 0xC6 else W(i16)); return 4
        if op in (0x8A, 0x9A, 0xAA, 0xBA):
            q, bit = x, b[3] >> 4; v = self.bget(q); s = (v >> bit) & 1
            take = s if op in (0x8A, 0xAA) else not s
            if op in (0xAA, 0xBA): self.N, self.Z, self.E, self.V, self.C = s, int(not s), 0, 0, 0   # ISM JBC/JNBS
            if op == 0xAA and s: self.bset(q, v & ~(1 << bit))
            if op == 0xBA and not s: self.bset(q, v | 1 << bit)
            return ('j', rel4) if take else 4
        if op in (0x2A, 0x3A, 0x4A, 0x5A, 0x6A, 0x7A):               # ISM: xA QQ ZZ qz  (Z.z = dest, Q.q = source)
            q = (self.bget(x) >> (b[3] >> 4)) & 1
            d = self.bget(b[2]); z = b[3] & 15; dz = (d >> z) & 1
            self.E, self.Z, self.V, self.C, self.N = 0, int(not (dz | q)), dz | q, dz & q, dz ^ q
            r = {0x3A: q ^ 1, 0x4A: q, 0x5A: dz | q, 0x6A: dz & q, 0x7A: dz ^ q}.get(op)
            if op in (0x3A, 0x4A):
                self.Z, self.N, self.C, self.V = int(not q), q, 0, 0
            if r is not None:
                self.bset(b[2], d | 1 << z if r else d & ~(1 << z))
            return 4
        if op in (0x0A, 0x1A):
            msk, dat = (b[2], b[3]) if op == 0x0A else (b[3], b[2]); sh = 0 if op == 0x0A else 8
            v = self.bget(x); v = (v & ~(msk << sh)) | dat << sh        # ISM: (byte AND NOT op2) OR op3
            self.bset(x, v); self.nz(v, 16); self.E = self.V = self.C = 0; return 4
        if op in (0x80, 0x90, 0xA0, 0xB0, 0x86, 0x96, 0xA6, 0xB6, 0x82, 0x92, 0xA2, 0xB2):
            s = n if op & 0xF == 0 else (i16 if op & 0xF == 6 else W(i16))
            idx = m if op & 0xF == 0 else x
            a = r[m] if op & 0xF == 0 else self.rget(x)
            self.alu(4, a, s, 16)
            d = {0x80: 1, 0x90: 2, 0xA0: -1, 0xB0: -2}[op & 0xF0]
            (r.__setitem__(m, (a + d) & 0xFFFF) if op & 0xF == 0 else self.rset(idx, a + d)); return 2 if op & 0xF == 0 else 4
        if op in (0x81, 0x91):
            if op == 0x81: r[n] = self.alu(2, 0, r[n], 16)
            else: e0 = int(r[n] == 0x8000); r[n] = self.nz(~r[n], 16); self.E, self.V, self.C = e0, 0, 0
            return 2
        if op in (0xA1, 0xB1):
            if op == 0xA1: self.sb(n, self.alu(2, 0, self.gb(n), 8))
            else: e0 = int(self.gb(n) == 0x80); self.sb(n, self.nz(~self.gb(n), 8)); self.E, self.V, self.C = e0, 0, 0
            return 2
        if op in (0x0B, 0x1B):
            a, c = r[n], r[m]
            if op == 0x0B: a, c = (a - 0x10000 if a & 0x8000 else a), (c - 0x10000 if c & 0x8000 else c)
            full = a * c; p = full & 0xFFFFFFFF; self.wr16(0xFE0E, p & 0xFFFF); self.wr16(0xFE0C, p >> 16)
            ov = not -0x8000 <= full <= 0x7FFF if op == 0x0B else full > 0xFFFF   # ISM: V = result does not fit a word
            self.Z = int(p == 0); self.N = p >> 31; self.C = self.E = 0; self.V = int(ov); return 2
        if op in (0x4B, 0x5B, 0x6B, 0x7B):
            dv = r[n]
            if not dv: self.V, self.E, self.C, self.Z, self.N = 1, 0, 0, 1, 0; return 2   # MD not changed
            md = self.rd16(0xFE0E) if op in (0x4B, 0x5B) else self.rd16(0xFE0C) << 16 | self.rd16(0xFE0E)
            if op in (0x4B, 0x6B):
                bits = 16 if op == 0x4B else 32
                md = md - (1 << bits) if md >> (bits - 1) else md; dv = dv - 0x10000 if dv & 0x8000 else dv
                q = int(md / dv); rm = md - q * dv
            else:
                q, rm = divmod(md, dv)
            self.wr16(0xFE0E, q & 0xFFFF); self.wr16(0xFE0C, rm & 0xFFFF)
            self.V = int(not -0x8000 <= q <= 0x7FFF) if op in (0x4B, 0x6B) else int(q > 0xFFFF)
            self.nz(q, 16); self.C = self.E = 0; return 2
        if op == 0xD1:
            k = n >> 2
            if k == 2: self.esfr = 1; self.extn = (n & 3) + 1
            elif k == 0: self.atomn = (n & 3) + 1
            else: raise Stop(f'D1 {x:02X} at {pc:06X}')
            return 2
        if op in (0xDC, 0xD7):
            k = n >> 2
            if op == 0xDC: v = r[m]
            else: v = (b[2] | (b[3] & 3) << 8) if n & 4 else b[2]
            self.ext = ('P' if k & 1 else 'S', v & (0x3FF if k & 1 else 0xFF))
            if k >= 2: self.esfr = 1
            self.extn = (n & 3) + 1
            return 2 if op == 0xDC else 4
        if op in (0xCC, 0xA5, 0xA7, 0xB5): return 2 if op == 0xCC else 4
        if op == 0xFB:                                                   # RETI: IP, CSP (segmented), PSW
            ip = self.st.pop(); csp = self.st.pop(); self.wr16(0xFF10, self.st.pop())
            return ('j', csp << 16 | ip)
        if op == 0x9B:                                                   # TRAP #n
            self.trap(x >> 1, pc + 2); return None
        if op == 0xE2:                                                   # PCALL reg, caddr
            self.st += [self.rget(x), pc + 4 & 0xFFFF]; return ('j', pc & 0xFF0000 | i16)
        if op == 0x2B:                                                   # PRIOR Rn, Rm
            v, c = self.r[m], 0
            while v and not v & 0x8000 and c < 15: v = v << 1 & 0xFFFF; c += 1
            src = self.r[m]; self.r[n] = c if src else 0
            self.Z = int(src == 0); self.E = self.V = self.C = self.N = 0; return 2   # ISM: Z from the source
        if op == 0x87: self.idle = True; return 4                        # IDLE until an interrupt
        if op == 0xB7: raise Stop(f'SRST at {pc:06X}, reason 0x{self.ld(0xB040, 16):04X}')
        raise Stop(f'opcode {op:02X} {x:02X} at {pc:06X} not in emulator')
