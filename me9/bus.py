"""
Memory bus for the ME9 (MPC561/563) reference core: RAM/ROM regions on 4 KB pages, everything
else to a register space (periph.Regs) that logs unknown accesses instead of failing.

Map (internal space at 0x400000, IMMR[ISB] = 1, the only setting the boot uses):
  0x000000-0x1FFFFF  CS0 flash (the .bin), read-only
  0x400000-0x5FFFFF  on-chip flash space -> CS0 (FLEN = 0 / MPC561 path); 0x5C0000-0x5FFFFF is
                     also the DMBR dual mapping of the calibration (flash 0x1C0000-0x1FFFFF)
  0x6F8000-0x6F87FF  DECRAM (2 KB)
  0x702000-0x703FFF  DPTRAM array (8 KB)
  0x7F8000-0x7FFFFF  CALRAM (32 KB)
  0x800000-0x83FFFF  CS1 RAM (256 KB)
  0x900000-0x93FFFF  CS2 (256 KB, modelled as RAM; device unknown)
  0xA00000-0xA07FFF  CS3 (32 KB, modelled as RAM)
  rest               register space / unmapped -> regs (logged)
"""
import struct
_I = struct.Struct('>I'); _H = struct.Struct('>H')
PAGE = 12


class Bus:
    def __init__(self, flash, regs):
        assert len(flash) == 0x200000
        self.flash = bytes(flash)
        self.regs = regs
        self.decram = bytearray(0x800)
        self.dptram = bytearray(0x2000)
        self.calram = bytearray(0x8000)
        self.cs1 = bytearray(0x40000)
        self.cs2 = bytearray(0x40000)
        self.cs3 = bytearray(0x8000)
        self.rpage = [None] * (1 << (24 - PAGE))          # 16 MB, 4 KB pages: (buf, base) or None
        self.wpage = [None] * (1 << (24 - PAGE))
        self.flash_writes = []
        def m(lo, hi, buf, off, writable):
            for a in range(lo, hi, 1 << PAGE):
                p = a >> PAGE
                self.rpage[p] = (buf, off + (a - lo))
                if writable: self.wpage[p] = (buf, off + (a - lo))
        m(0x000000, 0x200000, self.flash, 0, False)
        m(0x400000, 0x600000, self.flash, 0, False)        # CS0 seen through the on-chip flash space
        m(0x702000, 0x704000, self.dptram, 0, True)
        m(0x7F8000, 0x800000, self.calram, 0, True)
        m(0x800000, 0x840000, self.cs1, 0, True)
        m(0x900000, 0x940000, self.cs2, 0, True)
        m(0xA00000, 0xA08000, self.cs3, 0, True)
        # DECRAM shares its 4 KB page with BBC registers: slow path (see _slow)

    def cacheable(self, pc):
        return pc < 0x200000 or 0x400000 <= pc < 0x600000

    def fetch(self, a):
        return self.rd32(a)

    # ---- fast paths ----
    def rd32(self, a):
        p = self.rpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: return _I.unpack_from(p[0], p[1] + (a & 0xFFF))[0]
        return self._slow_rd(a, 4)

    def rd16(self, a):
        p = self.rpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: return _H.unpack_from(p[0], p[1] + (a & 0xFFF))[0]
        return self._slow_rd(a, 2)

    def rd8(self, a):
        p = self.rpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: return p[0][p[1] + (a & 0xFFF)]
        return self._slow_rd(a, 1)

    def wr32(self, a, v):
        p = self.wpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: _I.pack_into(p[0], p[1] + (a & 0xFFF), v); return
        self._slow_wr(a, 4, v)

    def wr16(self, a, v):
        p = self.wpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: _H.pack_into(p[0], p[1] + (a & 0xFFF), v); return
        self._slow_wr(a, 2, v)

    def wr8(self, a, v):
        p = self.wpage[(a >> PAGE) & 0xFFF] if a < 0x1000000 else None
        if p is not None: p[0][p[1] + (a & 0xFFF)] = v; return
        self._slow_wr(a, 1, v)

    # ---- slow paths ----
    def _slow_rd(self, a, n):
        if 0x6F8000 <= a < 0x6F8800:
            return int.from_bytes(self.decram[a - 0x6F8000:a - 0x6F8000 + n], 'big')
        return self.regs.read(a, n)

    def _slow_wr(self, a, n, v):
        if 0x6F8000 <= a < 0x6F8800:
            self.decram[a - 0x6F8000:a - 0x6F8000 + n] = v.to_bytes(n, 'big'); return
        if a < 0x200000 or 0x400000 <= a < 0x600000:
            # writes to CS0 are flash commands (the boot probes the flash type); logged
            self.flash_writes.append((a, n, v))
            if len(self.flash_writes) > 1000: del self.flash_writes[:500]
            return
        self.regs.write(a, n, v)
