"""Runs 360101's own EEPROM code (save loop 0x893C14, page save 0x892DC2, driver 0x892516/0x89266E,
SSC routines 0x8230F6/0x823136/0x823194) on the C167 core, with the SSC hardware and an ST SPI EEPROM
modelled per their datasheets (C167CS UM ch.12, 95040 / M95160 instruction tables)."""
from c167emu import C167
from me7suite.eeprom import PAGE_DESC, fix_checksums


class SpiEeprom:
    """95040: 9-bit address, A8 = opcode bit 3, 16-byte pages. M95160+: 2 address bytes, 32-byte pages."""
    def __init__(self, data, wide=False):
        self.d, self.wide = bytearray(data), wide
        self.page = 32 if wide else 16
        self.wel = 0; self.cs = 1; self.st = []; self.writes = []; self.pending = None
        self.bp = 0; self.newsr = None; self.blocked = 0   # BP1/BP0 (datasheet table 2)

    def select(self, low):
        if low and self.cs:
            self.st, self.pending, self.newsr = [], None, None
        if not low and not self.cs:
            cmd = self.st[0] if self.st else None
            if self.pending and self.wel:
                a, data = self.pending
                n = len(self.d)
                lo = (n - n // 4, n - n // 2, 0)[self.bp - 1] if self.bp else n      # protected from lo to the end
                for i, v in enumerate(data):                     # page write wraps inside the page
                    adr = (a & ~(self.page - 1)) | ((a + i) & (self.page - 1))
                    if adr >= lo: self.blocked += 1
                    else: self.d[adr] = v
                self.writes.append((a, bytes(data))); self.wel = 0
            elif self.newsr is not None and self.wel:
                self.bp = (self.newsr >> 2) & 3; self.wel = 0
            elif cmd == 0x06: self.wel = 1
            elif cmd == 0x04: self.wel = 0
        self.cs = 0 if low else 1

    def xfer(self, v):
        if self.cs: return 0xFF
        self.st.append(v); s = self.st; op = s[0] if self.wide else s[0] & 0xF7
        hi = 0 if self.wide else (s[0] >> 3) & 1
        if op == 0x05: return 0xF0 | self.bp << 2 | self.wel << 1   # RDSR: b7-b4 read 1, BP1 BP0, WEL, WIP=0
        if op == 0x01 and len(s) == 2: self.newsr = v                       # WRSR data byte
        na = 3 if self.wide else 2                               # bytes before data
        if op == 0x03 and len(s) > na:
            a = (s[1] << 8 | s[2]) if self.wide else (hi << 8 | s[1])
            return self.d[(a + len(s) - na - 1) % len(self.d)]
        if op == 0x02 and len(s) > na:
            a = (s[1] << 8 | s[2]) if self.wide else (hi << 8 | s[1])
            self.pending = (a, s[na:])
        return 0xFF


class FW:
    SLOTS, STATUS, INDEX, ARM = 0x383B30, 0x383B10, 0x38286C, 0x383C72

    def __init__(self, flash, ee, wide=False):
        e = self.e = C167(flash)
        self.spi = SpiEeprom(ee, wide)
        self.errors = []
        for a, v in ((0xFE00, 0x204), (0xFE02, 0x205), (0xFE04, 0xE0), (0xFE06, 3)):
            e.wr16(a, v)
        rx = [0xFF]; t4 = [0]; p4 = [0x80]
        e.hook(0xF0B0, wr=lambda v: rx.__setitem__(0, self.spi.xfer(v & 0xFF)))      # SSCTB
        e.hook(0xF0B2, rd=lambda: rx[0])                                              # SSCRB
        e.hook(0xFE44, rd=lambda: (t4.__setitem__(0, (t4[0] + 1) & 0xFFFF), t4[0])[1])  # T4 runs
        e.hook(0xFFC8, rd=lambda: p4[0], wr=lambda v: (self.spi.select(not v & 0x80), p4.__setitem__(0, v)))
        e.stubs = {0x892392: lambda e: self.errors.append(e.r[12])}                   # error log only
        if wide:
            e.m[0xFD9A] |= 2                                                          # FD9A.1 = 2-byte mode
        # RAM as start-up leaves it (0x893196): copies of every page with desc bit 1, loop idle, queue empty
        for p in range(32):
            d = PAGE_DESC[p]
            if d & 2 and d >> 8 != 0xFF:
                o = self.SLOTS + (d >> 8) * 16
                e.m[o:o + 16] = ee[p * 16:p * 16 + 16]
        e.m[self.STATUS:self.STATUS + 32] = bytes(32)
        e.m[self.INDEX] = 0x20; e.wr16(self.ARM, 0)
        for i in range(8): e.wr16(0x382828 + 2 * i, 0xFFFF)
        e.m[0x38286D] = e.m[0x382871] = 0
        e.r[0] = 0xFC80                                                               # C stack (R0)
        e.wr16(0x380010, 2)                                                           # SSC timeout (0x8230E0, R14=2)

    def slot(self, page): return self.SLOTS + (PAGE_DESC[page] >> 8) * 16

    def tool_write(self, page, data):                     # what me7.write_eeprom_page_kwp does over 0x3D
        self.e.m[self.slot(page):self.slot(page) + 16] = data
        self.e.m[self.INDEX] = page
        self.e.wr16(self.ARM, 0x0101)

    def run_cyclic(self, n=64):
        for i in range(n):
            self.e.call(0x893C14)
            if self.e.rd16(self.ARM) == 0:
                return i + 1
        return None


def image():
    """realistic 95040 image: mirror pairs identical (as the ECU keeps them), checksums valid"""
    d = bytearray((i * 29 + 7) & 0xFF for i in range(512))
    for p in range(1, 32):
        lo = [q for q in range(p) if PAGE_DESC[q] >> 8 == PAGE_DESC[p] >> 8 and PAGE_DESC[p] & 0x40]
        if lo: d[p * 16:p * 16 + 14] = d[lo[0] * 16:lo[0] * 16 + 14]
    return bytes(fix_checksums(bytes(d))[0])
