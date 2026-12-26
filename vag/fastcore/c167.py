"""
C167 CPU core for Bosch ME7 (Volvo P2/P80) firmware emulation.
Instruction set per Infineon "C166 Family Instruction Set Manual" V2.0 (2001-03).

Memory model (physical, 24-bit):
  0x000000-0x0FFFFF  external flash (the .bin), read-only
  0x300000-0x31FFFF  external RAM (CS1, ADDRSEL1=0x3005 on 50GPHJ)
  0x00E000-0x00FFFF  on-chip: XRAM / CAN / ESFR / IRAM / SFR (overlays flash)
Peripherals are handled by a separate object (see periph.py) through
read/write hooks on SFR addresses.
"""

import struct

# ---- SFR addresses (physical) -------------------------------------------
DPP0, DPP1, DPP2, DPP3 = 0xFE00, 0xFE02, 0xFE04, 0xFE06
CSP = 0xFE08
MDH, MDL = 0xFE0C, 0xFE0E
CP, SP = 0xFE10, 0xFE12
STKOV, STKUN = 0xFE14, 0xFE16
PSW = 0xFF10
SYSCON = 0xFF12
MDC = 0xFF0E
ZEROS, ONES = 0xFF1C, 0xFF1E
TFR = 0xFFAC

F_N, F_C, F_V, F_Z, F_E = 1, 2, 4, 8, 16
F_MULIP, F_USR0 = 32, 64
F_IEN = 0x800

INTERNAL_LO = 0xE000      # 0x00E000..0x00FFFF is on-chip


class CPUHalt(Exception):
    pass


class C167:
    def __init__(self, flash: bytes, periph=None):
        self.flash = bytearray(flash)
        self.flash_size = len(flash)
        self.iram = bytearray(0x10000)          # only 0xE000.. used
        self.xram_lo = None                      # optional 0xC000..0xDFFF XRAM
        self.extram = bytearray(0x20000)        # 0x300000..0x31FFFF
        self.periph = periph
        self.read_hooks = {}                     # phys word addr -> fn() -> value
        self.write_hooks = {}                    # phys word addr -> fn(value)
        self.ip = 0
        self.ext_count = 0
        self.ext_kind = 0                        # 0 none, 1 page, 2 segment
        self.ext_val = 0
        self.ext_esfr = False
        self.atomic = 0
        self.icount = 0
        self.trace = None                        # optional callable(cpu, pc, op)
        self.unmapped = {}                       # phys -> count
        self.flash_writes = 0
        self.halted = False
        self.reset()

    # ------------------------------------------------------------------ reset
    def reset(self):
        m = self.iram
        for a in (DPP0, DPP1, DPP2, DPP3):
            pass
        self._w16i(DPP0, 0); self._w16i(DPP1, 1); self._w16i(DPP2, 2); self._w16i(DPP3, 3)
        self._w16i(CSP, 0); self._w16i(CP, 0xFC00); self._w16i(SP, 0xFC00)
        self._w16i(STKOV, 0xFA00); self._w16i(STKUN, 0xFC00)
        self._w16i(PSW, 0); self._w16i(SYSCON, 0x0000)
        self._w16i(ONES, 0xFFFF); self._w16i(ZEROS, 0)
        self.ip = 0
        self.ext_count = 0

    # ------------------------------------------------------ raw internal io
    def _r16i(self, a):
        return self.iram[a] | (self.iram[a + 1] << 8)

    def _w16i(self, a, v):
        self.iram[a] = v & 0xFF
        self.iram[a + 1] = (v >> 8) & 0xFF

    # ------------------------------------------------------ physical memory
    def phys_read8(self, a):
        if a < 0x10000:
            if a >= INTERNAL_LO:
                if a >= 0xF000 and (a & ~1) in self.read_hooks:
                    v = self.read_hooks[a & ~1](a & ~1)
                    return (v >> 8) & 0xFF if a & 1 else v & 0xFF
                return self.iram[a]
            if self.xram_lo is not None and a >= 0xC000:
                return self.xram_lo[a - 0xC000]
            return self.flash[a]
        if a < self.flash_size:
            return self.flash[a]
        if 0x300000 <= a < 0x320000:
            return self.extram[a - 0x300000]
        self.unmapped[a] = self.unmapped.get(a, 0) + 1
        return 0xFF

    def phys_read16(self, a):
        a &= ~1
        if a < 0x10000:
            if a >= INTERNAL_LO:
                h = self.read_hooks.get(a) if a >= 0xF000 else None
                if h is not None:
                    return h(a) & 0xFFFF
                return self.iram[a] | (self.iram[a + 1] << 8)
            if self.xram_lo is not None and a >= 0xC000:
                x = self.xram_lo
                return x[a - 0xC000] | (x[a - 0xBFFF] << 8)
            f = self.flash
            return f[a] | (f[a + 1] << 8)
        if a < self.flash_size:
            f = self.flash
            return f[a] | (f[a + 1] << 8)
        if 0x300000 <= a < 0x320000:
            e = self.extram
            o = a - 0x300000
            return e[o] | (e[o + 1] << 8)
        self.unmapped[a] = self.unmapped.get(a, 0) + 1
        return 0xFFFF

    def phys_write8(self, a, v):
        v &= 0xFF
        if a < 0x10000:
            if a >= INTERNAL_LO:
                aw = a & ~1
                if a >= 0xF000 and aw in self.write_hooks:
                    old = self.iram[aw] | (self.iram[aw + 1] << 8)
                    new = (old & 0x00FF) | (v << 8) if a & 1 else (old & 0xFF00) | v
                    self.write_hooks[aw](aw, new, 1 + (a & 1))
                    return
                self.iram[a] = v
                return
            if self.xram_lo is not None and a >= 0xC000:
                self.xram_lo[a - 0xC000] = v
                return
            self.flash_writes += 1
            return
        if 0x300000 <= a < 0x320000:
            self.extram[a - 0x300000] = v
            return
        if a < self.flash_size:
            self.flash_writes += 1
            return
        self.unmapped[a] = self.unmapped.get(a, 0) + 1

    def phys_write16(self, a, v):
        a &= ~1
        v &= 0xFFFF
        if a < 0x10000:
            if a >= INTERNAL_LO:
                if a >= 0xF000:
                    h = self.write_hooks.get(a)
                    if h is not None:
                        h(a, v, 3)
                        return
                self.iram[a] = v & 0xFF
                self.iram[a + 1] = v >> 8
                return
            if self.xram_lo is not None and a >= 0xC000:
                self.xram_lo[a - 0xC000] = v & 0xFF
                self.xram_lo[a - 0xBFFF] = v >> 8
                return
            self.flash_writes += 1
            return
        if 0x300000 <= a < 0x320000:
            o = a - 0x300000
            self.extram[o] = v & 0xFF
            self.extram[o + 1] = v >> 8
            return
        if a < self.flash_size:
            self.flash_writes += 1
            return
        self.unmapped[a] = self.unmapped.get(a, 0) + 1

    # ------------------------------------------------ address translation
    def data_addr(self, a16):
        """16-bit long/indirect address -> physical, honouring EXTP/EXTS."""
        a16 &= 0xFFFF
        if self.ext_count:
            if self.ext_kind == 1:
                return ((self.ext_val & 0x3FF) << 14) | (a16 & 0x3FFF)
            if self.ext_kind == 2:
                return ((self.ext_val & 0xFF) << 16) | a16
        dpp = self.iram[0xFE00 + ((a16 >> 14) << 1)] | (self.iram[0xFE01 + ((a16 >> 14) << 1)] << 8)
        return ((dpp & 0x3FF) << 14) | (a16 & 0x3FFF)

    def mem_r16(self, a16):
        return self.phys_read16(self.data_addr(a16))

    def mem_r8(self, a16):
        return self.phys_read8(self.data_addr(a16))

    def mem_w16(self, a16, v):
        self.phys_write16(self.data_addr(a16), v)

    def mem_w8(self, a16, v):
        self.phys_write8(self.data_addr(a16), v)

    # --------------------------------------------------------------- GPRs
    def cp(self):
        return self.iram[CP] | (self.iram[CP + 1] << 8)

    def R(self, n):
        a = (self.iram[CP] | (self.iram[CP + 1] << 8)) + 2 * n
        return self.phys_read16(a)

    def setR(self, n, v):
        a = (self.iram[CP] | (self.iram[CP + 1] << 8)) + 2 * n
        self.phys_write16(a, v)

    def Rb(self, n):
        a = (self.iram[CP] | (self.iram[CP + 1] << 8)) + n
        return self.phys_read8(a)

    def setRb(self, n, v):
        a = (self.iram[CP] | (self.iram[CP + 1] << 8)) + n
        self.phys_write8(a, v)

    # ----------------------------------------------------- reg / bitoff
    def reg_addr(self, r, byte=False):
        """'reg' short address -> physical address (word or byte)."""
        if r >= 0xF0:
            if byte:
                return self.cp() + (r & 0xF)
            return self.cp() + 2 * (r & 0xF)
        if self.ext_esfr and self.ext_count:
            return 0xF000 + 2 * r
        return 0xFE00 + 2 * r

    def reg_r16(self, r):
        return self.phys_read16(self.reg_addr(r))

    def reg_w16(self, r, v):
        self.phys_write16(self.reg_addr(r), v)

    def reg_r8(self, r):
        return self.phys_read8(self.reg_addr(r, True))

    def reg_w8(self, r, v):
        a = self.reg_addr(r, True)
        if r < 0xF0:
            # byte write to SFR via reg: low byte written, high byte cleared? No:
            # only low byte addressed, high byte unchanged.
            self.phys_write8(a, v)
        else:
            self.phys_write8(a, v)

    def bitoff_addr(self, b):
        if b < 0x80:
            return 0xFD00 + 2 * b
        if b < 0xF0:
            if self.ext_esfr and self.ext_count:
                return 0xF100 + 2 * (b & 0x7F)
            return 0xFF00 + 2 * (b & 0x7F)
        return self.cp() + 2 * (b & 0xF)

    # ----------------------------------------------------------- PSW
    def psw(self):
        return self.iram[PSW] | (self.iram[PSW + 1] << 8)

    def set_psw(self, v):
        self.iram[PSW] = v & 0xFF
        self.iram[PSW + 1] = (v >> 8) & 0xFF

    def set_flags(self, mask, bits):
        p = self.psw()
        self.set_psw((p & ~mask) | bits)

    # ----------------------------------------------------------- stack
    def push(self, v):
        sp = (self._r16i(SP) - 2) & 0xFFFF
        self._w16i(SP, sp)
        self.phys_write16(sp, v)

    def pop(self):
        sp = self._r16i(SP)
        v = self.phys_read16(sp)
        self._w16i(SP, (sp + 2) & 0xFFFF)
        return v

    def seg_enabled(self):
        return not (self._r16i(SYSCON) & 0x0800)

    # ------------------------------------------------------- conditions
    def cond(self, c):
        p = self.iram[PSW]
        N = p & 1; C = (p >> 1) & 1; V = (p >> 2) & 1; Z = (p >> 3) & 1; E = (p >> 4) & 1
        if c == 0: return True
        if c == 1: return not (Z or E)
        if c == 2: return Z
        if c == 3: return not Z
        if c == 4: return V
        if c == 5: return not V
        if c == 6: return N
        if c == 7: return not N
        if c == 8: return C
        if c == 9: return not C
        if c == 0xA: return not (Z or (N ^ V))
        if c == 0xB: return Z or (N ^ V)
        if c == 0xC: return N ^ V
        if c == 0xD: return not (N ^ V)
        if c == 0xE: return not (Z or C)
        return Z or C   # 0xF ULE

    def fetch16(self, off):
        a = (self.iram[CSP] << 16) | ((self.ip + off) & 0xFFFF)
        return self.phys_read16(a)

    def code_phys(self):
        return (self.iram[CSP] << 16) | self.ip

    # -------------------------------------------------- interrupts
    def raise_trap(self, num, ilvl=None):
        psw = self.psw()
        self.push(psw)
        if self.seg_enabled():
            self.push(self._r16i(CSP))
            self._w16i(CSP, 0)
        self.push(self.ip)
        if ilvl is not None:
            psw = (psw & 0x0FFF) | (ilvl << 12)
        self.set_psw(psw & ~F_MULIP)
        self.ip = (num * 4) & 0xFFFF
        self.ext_count = 0
