"""SH7058 on-chip peripherals, modelled from the SH7058 hardware manual (REJ09B0046, rev. 3.0).

Each model owns an address range and answers rd(a, n) / wr(a, n, v); tick(pclk) advances it by
peripheral-clock cycles; irqs() lists the interrupt vectors it requests now. The INTC turns
those into one interrupt for the CPU using IPRA-IPRL.

Timing is approximate: one instruction = one CPU clock (Iphi), Pphi = Iphi / 2 (manual: 40 MHz
peripheral clock at 80 MHz CPU clock). Good enough for "the timer ticks and interrupts come".

Board inputs (pins, analog inputs) come from Board; every input the code reads is counted there,
so a run reports what it assumed about the outside world.
"""
import collections

ICLK = 80_000_000
PCLK = ICLK // 4                 # P phi = 2 x EXTAL, at most 20 MHz (manual table 5.3); the ECU's
                                 # CAN set-up (BCR0 1, BCR1 E320: 20 tq of 2 P cycles at 500 kbit/s) says 20 MHz


# ------------------------------------------------------------------------- register helper
class Regs:
    """Registers by address. Accesses that cover part of a register, or several registers, are
    split and merged byte by byte (big-endian)."""
    def __init__(self):
        self.r = {}                        # start address -> (size, get(), put(value))
        self.byaddr = {}                   # every byte address -> start address

    def add(self, a, size, get, put=None):
        self.r[a] = (size, get, put)
        for i in range(size): self.byaddr[a + i] = a

    def handles(self, a): return a in self.byaddr

    def rd(self, a, n):
        out = 0
        i = 0
        while i < n:
            s = self.byaddr.get(a + i)
            if s is None: out = out << 8; i += 1; continue
            size, get, _ = self.r[s]
            v = get() & ((1 << 8 * size) - 1)
            take = min(size - (a + i - s), n - i)                 # bytes of this register used
            shift = 8 * (s + size - (a + i) - take)
            out = (out << 8 * take) | ((v >> shift) & ((1 << 8 * take) - 1))
            i += take
        return out

    def wr(self, a, n, v):
        i = 0
        while i < n:
            s = self.byaddr.get(a + i)
            if s is None: i += 1; continue
            size, get, put = self.r[s]
            off = a + i - s; take = min(size - off, n - i)
            part = (v >> 8 * (n - i - take)) & ((1 << 8 * take) - 1)
            if put:
                if take == size: put(part)
                else:                                             # read-modify-write the rest
                    cur = get() & ((1 << 8 * size) - 1)
                    sh = 8 * (size - off - take); m = ((1 << 8 * take) - 1) << sh
                    put((cur & ~m) | (part << sh))
            i += take


class Model:
    lo = hi = 0
    name = '?'
    def __init__(self): self.regs = Regs()
    def rd(self, a, n): return self.regs.rd(a, n) if self.regs.handles(a) else None
    def wr(self, a, n, v):
        if not self.regs.handles(a): return False
        self.regs.wr(a, n, v); return True
    def tick(self, pclk): pass
    def irqs(self): return ()
    def reset(self): pass


def flag_write(old, new, clear_only):
    """Write-0-to-clear flags (bits in clear_only): a 1 written leaves them as they are."""
    return (new & ~clear_only) | (old & new & clear_only)


# ------------------------------------------------------------------------- board inputs
class Board:
    """Pin levels and analog inputs the ECU's outside world presents. Defaults: every pin low,
    NMI high, every analog input 0. Each read of an input pin is counted in .seen."""
    def __init__(self, pins=None, analog=None, timed=None):
        self.pins = collections.defaultdict(int)       # 'A' -> 16-bit level of port A pins
        self.now = 0                                   # instructions run (set by the run loop)
        self.timed = sorted(timed or [])               # [(instruction, 'PA13', level)]: pin changes
        self.nmi = 1
        self.analog = collections.defaultdict(int)     # AN number -> 10-bit value
        self.seen = collections.Counter()              # ('PA13', level) -> reads
        self.sci_dev = {}                              # channel -> f(byte sent) -> byte received
        self.sci_log = collections.defaultdict(list)   # channel -> [(sent, received)]
        for k, v in (pins or {}).items(): self.set_pin(k, v)
        for k, v in (analog or {}).items(): self.analog[int(k)] = v

    def set_pin(self, k, v):
        if k == 'NMI': self.nmi = v; return
        port, bit = k[1], int(k[2:])
        self.pins[port] = (self.pins[port] & ~(1 << bit)) | ((v & 1) << bit)

    def sci_exchange(self, c, out):
        """Clocked synchronous SCI: the byte the device clocks back while `out` is sent.
        No device attached: the line idles high, 0xFF (an assumption, counted)."""
        f = self.sci_dev.get(c)
        v = f(out) if f else 0xFF
        if not f: self.seen[('SCI%d no device, read' % c, v)] += 1
        self.sci_log[c].append((out, v)); return v

    def port(self, p, mask):
        while self.timed and self.timed[0][0] <= self.now:
            t, k, v = self.timed.pop(0); self.set_pin(k, v); self.seen[('%s set to %d at' % (k, v), t)] += 1
        v = self.pins[p]
        for b in range(16):
            if mask >> b & 1: self.seen[('P%s%d' % (p, b), v >> b & 1)] += 1
        return v


# ------------------------------------------------------------------------- INTC (section 7)
# Interrupt sources and the IPR field that sets their level: (vectors, register 0=IPRA .. 11=IPRL,
# field 3 = bits 15-12 .. 0 = bits 3-0). From table 7.3 / 7.4.
IPR_MAP = [
    ([64], 0, 3), ([65], 0, 2), ([66], 0, 1), ([67], 0, 0),                    # IRQ0-3
    ([68], 1, 3), ([69], 1, 2), ([70], 1, 1), ([71], 1, 0),                    # IRQ4-7
    ([72, 74], 2, 3), ([76, 78], 2, 2), ([80], 2, 1), ([84, 86], 2, 0),        # DMAC0/1, 2/3, ATU01, ATU02
    ([88, 90], 3, 3), ([92], 3, 2), ([96, 97, 98, 99], 3, 1), ([100, 101, 102, 103], 3, 0),
    ([104], 4, 3), ([108, 109, 110, 111], 4, 2), ([112, 113, 114, 115], 4, 1), ([116], 4, 0),
    ([120, 121, 122, 123], 5, 3), ([124], 5, 2), ([128, 129, 130, 131], 5, 1), ([132], 5, 0),
    ([136, 137, 138, 139], 6, 3), ([140], 6, 2), ([144, 145, 146, 147], 6, 1), ([148, 149, 150, 151], 6, 0),
    ([152, 153, 154, 155], 7, 3), ([156, 157, 158, 159], 7, 2), ([160, 161, 162, 163], 7, 1), ([164, 165, 166, 167], 7, 0),
    ([168, 169, 170, 171], 8, 3), ([172, 174], 8, 2), ([176, 178], 8, 1), ([180], 8, 0),
    ([184, 186, 187], 9, 3), ([188, 189, 190], 9, 2), ([192, 193, 194], 9, 1), ([196], 9, 0),
    ([200, 201, 202, 203], 10, 3), ([204, 205, 206, 207], 10, 2), ([208, 209, 210, 211], 10, 1), ([212, 213, 214, 215], 10, 0),
    ([216, 217, 218, 219], 11, 3), ([220, 221, 222, 223], 11, 2), ([224], 11, 1), ([228, 229, 230, 231], 11, 0),
]
VEC_IPR = {v: (reg, field) for vs, reg, field in IPR_MAP for v in vs}


class INTC(Model):
    lo, hi, name = 0xFFFFED00, 0xFFFFED1C, 'INTC'
    def __init__(self, board):
        super().__init__(); self.board = board
        self.ipr = [0] * 12; self.icr = 0; self.isr = 0
        for i in range(12):
            self.regs.add(0xFFFFED00 + 2 * i, 2, (lambda i=i: self.ipr[i]), (lambda v, i=i: self.ipr.__setitem__(i, v)))
        self.regs.add(0xFFFFED18, 2, lambda: (self.board.nmi << 15) | (self.icr & 0x01FF), lambda v: setattr(self, 'icr', v & 0x01FF))
        self.regs.add(0xFFFFED1A, 2, lambda: self.isr, lambda v: setattr(self, 'isr', self.isr & v & 0xFF))
        self.sources = []                   # models with irqs()
        self.taken = collections.Counter()

    def level(self, vec):
        reg, field = VEC_IPR[vec]
        return (self.ipr[reg] >> 4 * field) & 0xF

    def pending(self):
        """(level, vector) of the request the CPU would take, or None."""
        best = None
        for m in self.sources:
            for v in m.irqs():
                lv = self.level(v)
                if lv and (best is None or lv > best[0] or (lv == best[0] and v < best[1])): best = (lv, v)
        return best


# ------------------------------------------------------------------------- DMAC (section 10)
class DMAC(Model):
    lo, hi, name = 0xFFFFECB0, 0xFFFFED00, 'DMAC'
    VEC = [72, 74, 76, 78]
    def __init__(self, bus):
        super().__init__(); self.bus = bus
        self.sar = [0] * 4; self.dar = [0] * 4; self.tcr = [0] * 4; self.chcr = [0] * 4; self.dmaor = 0
        self.te_read = [False] * 4; self.done = collections.Counter()
        for c in range(4):
            b = 0xFFFFECC0 + 0x10 * c
            self.regs.add(b, 4, (lambda c=c: self.sar[c]), (lambda v, c=c: self.sar.__setitem__(c, v)))
            self.regs.add(b + 4, 4, (lambda c=c: self.dar[c]), (lambda v, c=c: self.dar.__setitem__(c, v)))
            self.regs.add(b + 8, 4, (lambda c=c: self.tcr[c]), (lambda v, c=c: self.tcr.__setitem__(c, v & 0xFFFFFF)))
            self.regs.add(b + 12, 4, (lambda c=c: self.chcr[c]), (lambda v, c=c: self.put_chcr(c, v)))
        self.regs.add(0xFFFFECB0, 2, lambda: self.dmaor, self.put_dmaor)

    def put_chcr(self, c, v):
        mask = 0x001F333F | (0x10000000 if c == 3 else 0) | (0x01000000 if c == 2 else 0)
        self.chcr[c] = flag_write(self.chcr[c], v & mask, 0x2)
        self.run()
    def put_dmaor(self, v):
        self.dmaor = flag_write(self.dmaor, v & 0x7, 0x6); self.run()

    def run(self):
        """Auto-request channels (RS = 11111) transfer at once; requests from peripherals
        (SCI, A/D, ATU) are not wired yet and are counted instead."""
        if not self.dmaor & 1 or self.dmaor & 6: return
        for c in range(4):
            ch = self.chcr[c]
            if not ch & 1 or ch & 2: continue
            if (ch >> 16) & 0x1F != 0x1F: self.done[('peripheral request, not wired', c)] += 1; continue
            size = {0: 1, 1: 2, 2: 4}.get((ch >> 4) & 3, 4)
            sm = (ch >> 12) & 3; dm = (ch >> 8) & 3
            step = {0: 0, 1: size, 2: -size}
            rd = {1: self.bus.rd8, 2: self.bus.rd16, 4: self.bus.rd32}[size]
            wr = {1: self.bus.wr8, 2: self.bus.wr16, 4: self.bus.wr32}[size]
            n = self.tcr[c] or 0x1000000
            s, d = self.sar[c], self.dar[c]
            for _ in range(n):
                wr(d, rd(s)); s = (s + step.get(sm, 0)) & 0xFFFFFFFF; d = (d + step.get(dm, 0)) & 0xFFFFFFFF
            self.sar[c], self.dar[c], self.tcr[c] = s, d, 0
            self.chcr[c] |= 2; self.done[('auto', c)] += n

    def irqs(self):
        return [self.VEC[c] for c in range(4) if self.chcr[c] & 6 == 6]


# ------------------------------------------------------------------------- I/O ports (section 22)
PORTS = {  # port: (data register, IO register); IOR bit 1 = output
    'A': (0xFFFFF726, 0xFFFFF720), 'B': (0xFFFFF738, 0xFFFFF730), 'C': (0xFFFFF73E, 0xFFFFF73A),
    'D': (0xFFFFF746, 0xFFFFF740), 'E': (0xFFFFF754, 0xFFFFF750), 'F': (0xFFFFF74E, 0xFFFFF748),
    'G': (0xFFFFF764, 0xFFFFF760), 'H': (0xFFFFF72C, 0xFFFFF728), 'J': (0xFFFFF76C, 0xFFFFF766),
    'K': (0xFFFFF778, 0xFFFFF770), 'L': (0xFFFFF75E, 0xFFFFF756),
}
class Ports(Model):
    """Data register reads give the latch on output pins and the board's level on input pins.
    Port function (PxCR), IO (PxIOR) and invert (PxIR) registers are kept as written."""
    lo, hi, name = 0xFFFFF720, 0xFFFFF780, 'ports'
    def __init__(self, board):
        super().__init__(); self.board = board
        self.dr = collections.defaultdict(int); self.ior = collections.defaultdict(int)
        self.other = {}
        for p, (dr, ior) in PORTS.items():
            self.regs.add(dr, 2, (lambda p=p: (self.dr[p] & self.ior[p]) | (self.board.port(p, ~self.ior[p] & 0xFFFF) & ~self.ior[p] & 0xFFFF)),
                          (lambda v, p=p: self.dr.__setitem__(p, v)))
            self.regs.add(ior, 2, (lambda p=p: self.ior[p]), (lambda v, p=p: self.ior.__setitem__(p, v)))
        for a in range(0xFFFFF720, 0xFFFFF780, 2):
            if not self.regs.handles(a):
                self.regs.add(a, 2, (lambda a=a: self.other.get(a, 0)), (lambda v, a=a: self.other.__setitem__(a, v)))


# ------------------------------------------------------------------------- WDT (section 13)
class WDT(Model):
    lo, hi, name = 0xFFFFEC10, 0xFFFFEC14, 'WDT'
    DIV = [2, 64, 128, 256, 512, 1024, 4096, 8192]
    def __init__(self, on_reset):
        super().__init__(); self.on_reset = on_reset; self.reset()
    def reset(self):
        self.tcsr = 0x18; self.tcnt = 0; self.rstcsr = 0x1F; self.acc = 0; self.ovf_read = False
        self.events = collections.Counter()
    def rd(self, a, n):
        if not self.lo <= a < self.hi: return None
        b = {0xFFFFEC10: self.tcsr, 0xFFFFEC11: self.tcnt, 0xFFFFEC12: 0, 0xFFFFEC13: self.rstcsr}
        return int.from_bytes(bytes(b.get(a + i, 0) for i in range(n)), 'big')
    def wr(self, a, n, v):
        if not self.lo <= a < self.hi: return False
        if n != 2: self.events['byte write ignored'] += 1; return True     # word writes only
        hi, lo = v >> 8, v & 0xFF
        if a == 0xFFFFEC10:
            if hi == 0x5A: self.tcnt = lo
            elif hi == 0xA5:
                self.tcsr = flag_write(self.tcsr, (lo & 0xE7) | 0x18, 0x80)
                if not self.tcsr & 0x20: self.tcnt = 0
        elif a == 0xFFFFEC12:
            if hi == 0xA5 and lo == 0: self.rstcsr &= 0x7F
            elif hi == 0x5A: self.rstcsr = (self.rstcsr & 0x80) | (lo & 0x60) | 0x1F
        return True
    def tick(self, pclk):
        if not self.tcsr & 0x20: return
        self.acc += pclk; d = self.DIV[self.tcsr & 7]
        if self.acc < d: return
        inc, self.acc = divmod(self.acc, d)
        t = self.tcnt + inc
        if t > 0xFF:
            self.tcnt = t & 0xFF
            if self.tcsr & 0x40:                           # watchdog mode
                self.rstcsr |= 0x80; self.events['watchdog overflow'] += 1
                if self.rstcsr & 0x40: self.on_reset('manual' if self.rstcsr & 0x20 else 'power-on')
                else: self.tcnt = 0; self.tcsr &= ~0x20 & 0xFF
            else:
                self.tcsr |= 0x80; self.events['interval overflow'] += 1
        else: self.tcnt = t
    def irqs(self):                                    # ITI: interval mode, OVF set
        return [224] if self.tcsr & 0xC0 == 0x80 else ()


# ------------------------------------------------------------------------- CMT (section 14)
class CMT(Model):
    lo, hi, name = 0xFFFFF710, 0xFFFFF720, 'CMT'
    DIV = [8, 32, 128, 512]; VEC = [188, 192]
    def __init__(self):
        super().__init__()
        self.cmstr = 0; self.csr = [0, 0]; self.cnt = [0, 0]; self.cor = [0xFFFF, 0xFFFF]; self.acc = [0, 0]
        self.matches = [0, 0]
        self.regs.add(0xFFFFF710, 2, lambda: self.cmstr, lambda v: setattr(self, 'cmstr', v & 3))
        for c in range(2):
            b = 0xFFFFF712 + 6 * c
            self.regs.add(b, 2, (lambda c=c: self.csr[c]), (lambda v, c=c: self.csr.__setitem__(c, flag_write(self.csr[c], v & 0xC3, 0x80))))
            self.regs.add(b + 2, 2, (lambda c=c: self.cnt[c]), (lambda v, c=c: self.cnt.__setitem__(c, v)))
            self.regs.add(b + 4, 2, (lambda c=c: self.cor[c]), (lambda v, c=c: self.cor.__setitem__(c, v)))
    def tick(self, pclk):
        for c in range(2):
            if not self.cmstr >> c & 1: continue
            self.acc[c] += pclk; d = self.DIV[self.csr[c] & 3]
            if self.acc[c] < d: continue
            inc, self.acc[c] = divmod(self.acc[c], d)
            # CMCNT counts up; when it matches CMCOR it is cleared (next count) and CMF set
            cnt, cor = self.cnt[c], self.cor[c]
            if cnt > cor:                                  # above the compare value: wraps first
                d = 0x10000 - cnt
                if inc < d: self.cnt[c] = cnt + inc; continue
                inc -= d; cnt = 0
            P = cor + 1; total = cnt + inc
            hits = (total + 1) // P - (cnt + 1) // P
            self.cnt[c] = total % P
            if hits: self.csr[c] |= 0x80; self.matches[c] += hits
    def irqs(self):
        return [self.VEC[c] for c in range(2) if self.csr[c] & 0xC0 == 0xC0]


# ------------------------------------------------------------------------- SCI (section 15)
class SCI(Model):
    """Five channels. Transmitted bytes are collected per channel in .tx; received bytes come
    from .rx_queue[ch] (empty: nothing arrives). SSR resets to 0x84 (TDRE, TEND)."""
    lo, hi, name = 0xFFFFF000, 0xFFFFF028, 'SCI'
    def __init__(self, board):
        super().__init__(); self.board = board
        self.smr = [0] * 5; self.brr = [0xFF] * 5; self.scr = [0] * 5; self.tdr = [0xFF] * 5
        self.ssr = [0x84] * 5; self.rdr = [0] * 5; self.sdcr = [0xF2] * 5
        self.busy = [0] * 5               # Pphi cycles until the byte in flight is sent
        self.tx = [bytearray() for _ in range(5)]; self.rx_queue = [collections.deque() for _ in range(5)]
        for c in range(5):
            b = 0xFFFFF000 + 8 * c
            self.regs.add(b, 1, (lambda c=c: self.smr[c]), (lambda v, c=c: self.smr.__setitem__(c, v)))
            self.regs.add(b + 1, 1, (lambda c=c: self.brr[c]), (lambda v, c=c: self.brr.__setitem__(c, v)))
            self.regs.add(b + 2, 1, (lambda c=c: self.scr[c]), (lambda v, c=c: self.scr.__setitem__(c, v)))
            self.regs.add(b + 3, 1, (lambda c=c: self.tdr[c]), (lambda v, c=c: self.tdr.__setitem__(c, v)))
            self.regs.add(b + 4, 1, (lambda c=c: self.ssr[c]), (lambda v, c=c: self.put_ssr(c, v)))
            self.regs.add(b + 5, 1, (lambda c=c: self.rdr[c]))
            self.regs.add(b + 6, 1, (lambda c=c: self.sdcr[c]), (lambda v, c=c: self.sdcr.__setitem__(c, (v & 0xFD) | 2)))
    def char_time(self, c):
        n = self.smr[c] & 3
        return 10 * 64 * (4 ** n) * (self.brr[c] + 1) // 2 if not self.smr[c] & 0x80 else 8 * 4 * (4 ** n) * (self.brr[c] + 1)
    def put_ssr(self, c, v):
        old = self.ssr[c]
        # TDRE RDRF ORER FER PER: write 0 to clear; TEND MPB: read only; MPBT: read/write
        self.ssr[c] = (old & 0x06) | (v & 0x01) | (old & v & 0xF8)
        if old & 0x80 and not v & 0x80 and self.scr[c] & 0x20:       # TDRE cleared: byte to send
            self.tx[c].append(self.tdr[c]); self.ssr[c] &= ~0x04 & 0xFF   # TEND = 0
            self.busy[c] = self.char_time(c)
    def tick(self, pclk):
        for c in range(5):
            if self.busy[c]:
                self.busy[c] -= pclk
                if self.busy[c] <= 0:
                    self.busy[c] = 0; self.ssr[c] |= 0x84
                    if self.smr[c] & 0x80 and self.scr[c] & 0x10:          # clocked sync: receive too
                        if self.ssr[c] & 0x40: self.ssr[c] |= 0x20           # RDRF still set: overrun
                        else: self.rdr[c] = self.board.sci_exchange(c, self.tx[c][-1]); self.ssr[c] |= 0x40
            if self.scr[c] & 0x10 and not self.ssr[c] & 0x40 and self.rx_queue[c]:
                self.rdr[c] = self.rx_queue[c].popleft(); self.ssr[c] |= 0x40
    def irqs(self):
        out = []
        for c in range(5):
            s, r = self.ssr[c], self.scr[c]; b = 200 + 4 * c
            if r & 0x40 and s & 0x38: out.append(b)          # ERI
            if r & 0x40 and s & 0x40: out.append(b + 1)      # RXI
            if r & 0x80 and s & 0x80: out.append(b + 2)      # TXI
            if r & 0x04 and s & 0x04: out.append(b + 3)      # TEI
        return out


# ------------------------------------------------------------------------- A/D (section 17)
class AD(Model):
    """Three converters: A/D0 = AN0-11 (ADDR0-11, F800), A/D1 = AN12-23 (F820), A/D2 = AN24-31
    (F840). Starting a conversion converts the selected group from the board's analog inputs."""
    lo, hi, name = 0xFFFFF800, 0xFFFFF880, 'A/D'
    BASE = [0xFFFFF800, 0xFFFFF820, 0xFFFFF840]; FIRST = [0, 12, 24]; NCH = [12, 12, 8]
    CSR = [0xFFFFF818, 0xFFFFF838, 0xFFFFF858]; VEC = [190, 194, 196]
    def __init__(self, board):
        super().__init__(); self.board = board
        self.addr = [0] * 32; self.csr = [0] * 3; self.cr = [0x0F] * 3; self.busy = [0] * 3
        self.other = {}
        for u in range(3):
            for i in range(self.NCH[u]):
                ch = self.FIRST[u] + i
                self.regs.add(self.BASE[u] + 2 * i, 2, (lambda ch=ch: self.addr[ch]))
            self.regs.add(self.CSR[u], 1, (lambda u=u: self.csr[u]), (lambda v, u=u: self.csr.__setitem__(u, flag_write(self.csr[u], v, 0x80))))
            self.regs.add(self.CSR[u] + 1, 1, (lambda u=u: self.cr[u]), (lambda v, u=u: self.put_cr(u, v)))
        for a in range(0xFFFFF800, 0xFFFFF880):
            if not self.regs.handles(a):
                self.regs.add(a, 1, (lambda a=a: self.other.get(a, 0)), (lambda v, a=a: self.other.__setitem__(a, v)))
    def put_cr(self, u, v):
        start = v & 0x20 and not self.cr[u] & 0x20
        self.cr[u] = (v & 0xF0) | 0x0F
        if start: self.busy[u] = (134 if v & 0x40 else 266) * len(self.channels(u))
    def channels(self, u):
        c = self.csr[u]; ch = c & 0xF; mode = (c >> 4) & 3
        if u == 2: return list(range(24, 32))
        if mode == 0: return [self.FIRST[u] + ch]
        return list(range(self.FIRST[u], self.FIRST[u] + {1: 4, 2: 8, 3: 12}[mode]))
    def tick(self, pclk):
        for u in range(3):
            if not self.busy[u]: continue
            self.busy[u] -= pclk
            if self.busy[u] > 0: continue
            for ch in self.channels(u):
                self.addr[ch] = (self.board.analog[ch] & 0x3FF) << 6
                self.board.seen[('AN%d' % ch, self.board.analog[ch])] += 1
            self.csr[u] |= 0x80
            if (self.csr[u] >> 4) & 3 and self.cr[u] & 0x10:           # continuous scan
                self.busy[u] = (134 if self.cr[u] & 0x40 else 266) * len(self.channels(u))
            else: self.busy[u] = 0; self.cr[u] &= ~0x20 & 0xFF
    def trigger(self, u):
        """ATU-II interval trigger: starts a conversion when TRGE is set and none is running"""
        if self.cr[u] & 0x80 and not self.cr[u] & 0x20:
            self.cr[u] |= 0x20; self.busy[u] = (134 if self.cr[u] & 0x40 else 266) * len(self.channels(u))
    def irqs(self):
        return [self.VEC[u] for u in range(3) if self.csr[u] & 0xC0 == 0xC0]


# ------------------------------------------------------------------------- ATU-II (section 11)
class ATU(Model):
    """ATU-II timers. Modelled: TSTR1-3, PSCR1-4, TCR clock selection; channel 0 (32-bit TCNT0,
    interval flags IIF1/IIF2A/IIF2B from ITVRR with A/D triggers, OVF0); channels 1-5 and 11
    (TCNT, GR output compare -> IMF, counter clear on compare for 3-5 (CCI), overflow); channels
    6 and 7 (TCNT up to CYLR -> CMF, cleared); channel 8 (DCNT down-counters started by DSTR,
    OSF on underflow). Input captures (ICR0, GR in capture mode), channel 9 event counters and
    channel 10 get no input edges: they never fire. Every other register is kept as written.
    Pin outputs (PWM, compare output levels, one-shot pulses) are not produced."""
    lo, hi, name = 0xFFFFF400, 0xFFFFF700, 'ATU-II'
    TSR = {0xF42C: 2, 0xF45E: 2, 0xF460: 2, 0xF62C: 2, 0xF62E: 2, 0xF480: 2, 0xF522: 2, 0xF5A2: 2,
           0xF66A: 2, 0xF69E: 2, 0xF6E8: 2, 0xF5CA: 2}

    def __init__(self, ad=None):
        super().__init__(); self.ad = ad
        self.mem = bytearray(0x700)          # indexed by address & 0xFFF
        self.acc = collections.Counter()
        self.flagbytes = {0xFFFF0000 | a + i for a, n in self.TSR.items() for i in range(n)}
        self.events = collections.Counter()
        grouped = collections.defaultdict(list)
        for tsr, tier, bit, vec in self._irq_sources(): grouped[(tsr & 0xFFF, tier & 0xFFF)].append((bit, vec))
        self._IRQ = [(ts, ti, bits) for (ts, ti), bits in grouped.items()]

    # raw register access (16-bit big-endian at a 0xFxxx offset)
    def g(self, a, n=2):
        o = a & 0xFFF; return int.from_bytes(self.mem[o:o + n], 'big')
    def s(self, a, v, n=2):
        o = a & 0xFFF; self.mem[o:o + n] = (v & ((1 << 8 * n) - 1)).to_bytes(n, 'big')
    def flag(self, a, bit): self.s(a, self.g(a) | (1 << bit))

    def rd(self, a, n):
        if not self.lo <= a < self.hi: return None
        o = a & 0xFFF; return int.from_bytes(self.mem[o:o + n], 'big')
    def wr(self, a, n, v):
        if not self.lo <= a < self.hi: return False
        b = v.to_bytes(n, 'big')
        for i in range(n):
            x = a + i; o = x & 0xFFF
            if x in self.flagbytes: self.mem[o] &= b[i]                 # flags: write 0 to clear
            elif x in (0xFFFFF666, 0xFFFFF667): self.mem[o] |= b[i]     # DSTR: only 1 can be written
            elif x == 0xFFFFF402: self.mem[o] = b[i] & 1                 # TSTR3
            elif 0xFFFFF404 <= x <= 0xFFFFF40B and not x & 1: self.mem[o] = b[i] & 0x1F   # PSCR1-4 (F404/6/8/A)
            else: self.mem[o] = b[i]
        return True

    # clocks
    def counts(self, key, pclk, div):
        """counter increments for `pclk` peripheral cycles at Pphi / div"""
        self.acc[key] += pclk
        n, self.acc[key] = divmod(self.acc[key], div)
        return n

    def up(self, key, a, pclk, div, compares=(), clear_on=(), ovf=None, bits=16):
        """advance a free-running up-counter at a; compares: [(GR address, TSR address, bit)];
        clear_on: compare addresses that also clear the counter; ovf: (TSR address, bit)."""
        inc = self.counts(key, pclk, div)
        if not inc: return
        old = self.g(a, bits // 8); top = 1 << bits
        new = old + inc
        clears = [self.g(c) for c in clear_on]
        if clears:
            period = min(clears) + 1
            if old < period:
                hits = (new + 1) // period - (old + 1) // period
                for ga, ta, bit in compares:
                    gv = self.g(ga)
                    if gv < period and self.passes(old, new, gv, period): self.flag(ta, bit)
                self.s(a, new % period, bits // 8)
                return
        for ga, ta, bit in compares:
            if self.passes(old, new, self.g(ga), top): self.flag(ta, bit)
        if new >= top and ovf: self.flag(*ovf)
        self.s(a, new % top, bits // 8)

    @staticmethod
    def passes(old, new, target, period):
        """does a counter going old -> new (mod period) reach `target`?"""
        if new - old >= period: return True
        t = target if target > old else target + period
        return old < t <= new

    def gr_compare(self, tior, nibble):
        """GR is an output compare register (IO bits 001-011)"""
        v = (self.mem[tior & 0xFFF] >> (4 * nibble)) & 7
        return 1 <= v <= 3
    def cci(self, tior, nibble):
        return (self.mem[tior & 0xFFF] >> (4 * nibble + 3)) & 1

    def tick(self, pclk):
        tstr1 = self.mem[0x401]; tstr2 = self.mem[0x400]; tstr3 = self.mem[0x402]
        p1 = (self.mem[0x404] & 0x1F) + 1; p2 = (self.mem[0x406] & 0x1F) + 1; p3 = (self.mem[0x408] & 0x1F) + 1
        sel = lambda v: 1 << v if v <= 5 else None        # CKSEL 0-5: phi'/1 .. phi'/32
        # channel 0: TCNT0, 32 bits, phi'
        if tstr1 & 1:
            inc = self.counts('0', pclk, p1)
            if inc:
                old = self.g(0xF430, 4); new = old + inc
                itv1, itv2a, itv2b = self.mem[0x424], self.mem[0x426], self.mem[0x428]
                for k in range(6, 14):
                    rises = ((new >> k) + 1) // 2 - ((old >> k) + 1) // 2      # 0 -> 1 steps of bit k
                    if not rises: continue
                    if 6 <= k <= 9:
                        if itv1 >> (k - 6) & 1: self.flag(0xF42C, 5)
                        if itv1 >> (k - 2) & 1: self.trigger_ad(2)
                    else:
                        if itv2a >> (k - 10) & 1: self.flag(0xF42C, 6)
                        if itv2a >> (k - 6) & 1: self.trigger_ad(0)
                        if itv2b >> (k - 10) & 1: self.flag(0xF42C, 7)
                        if itv2b >> (k - 6) & 1: self.trigger_ad(1)
                if new >> 32: self.flag(0xF42C, 4)
                self.s(0xF430, new, 4)
        # channel 1: TCNT1A with GR1A-H, TCNT1B with OCR1
        if tstr1 & 2 and sel(self.mem[0x45D] & 0xF):
            grs = [(0xF444 + 2 * i, 0xF45E, i) for i in range(8)
                   if self.gr_compare([0xF459, 0xF459, 0xF458, 0xF458, 0xF45B, 0xF45B, 0xF45A, 0xF45A][i], i & 1)]
            self.up('1A', 0xF440, pclk, p1 * sel(self.mem[0x45D] & 0xF), grs, (), (0xF45E, 8))
        if tstr1 & 8 and sel(self.mem[0x45C] & 0xF):
            self.up('1B', 0xF442, pclk, p1 * sel(self.mem[0x45C] & 0xF), [(0xF454, 0xF460, 0)], (), (0xF460, 8))
        # channel 2: TCNT2A with GR2A-H, TCNT2B with OCR2A-H
        if tstr1 & 4 and sel(self.mem[0x62B] & 0xF):
            grs = [(0xF604 + 2 * i, 0xF62C, i) for i in range(8)
                   if self.gr_compare([0xF627, 0xF627, 0xF626, 0xF626, 0xF629, 0xF629, 0xF628, 0xF628][i], i & 1)]
            self.up('2A', 0xF600, pclk, p1 * sel(self.mem[0x62B] & 0xF), grs, (), (0xF62C, 8))
        if tstr1 & 8 and sel(self.mem[0x62A] & 0xF):
            self.up('2B', 0xF602, pclk, p1 * sel(self.mem[0x62A] & 0xF), [(0xF614 + 2 * i, 0xF62E, i) for i in range(8)], (), (0xF62E, 8))
        # channels 3-5: TCNT with GRxA-D, optional clear on compare; flags all in TSR3
        for ch, start, base, tcr, tiora, tiorb, fb in ((3, 0x10, 0xF4A0, 0x4AC, 0xF4AB, 0xF4AA, 0),
                                                      (4, 0x20, 0xF4C0, 0x4CC, 0xF4CB, 0xF4CA, 5),
                                                      (5, 0x40, 0xF4E0, 0x4EC, 0xF4EB, 0xF4EA, 10)):
            if not tstr1 & start or not sel(self.mem[tcr] & 0xF): continue
            tiors = [(tiora, 0), (tiora, 1), (tiorb, 0), (tiorb, 1)]
            grs = [(base + 2 + 2 * i, 0xF480, fb + i) for i in range(4) if self.gr_compare(*tiors[i])]
            clr = [base + 2 + 2 * i for i in range(4) if self.gr_compare(*tiors[i]) and self.cci(*tiors[i])]
            self.up(str(ch), base, pclk, p1 * sel(self.mem[tcr] & 0xF), grs, clr, (0xF480, fb + 4))
        # channels 6 and 7: TCNTxA-D count up to CYLRxA-D, CMF and clear
        for ch, base, tsr, pk, tcra, tcrb, shift in ((6, 0xF500, 0xF522, p2, 0x521, 0x520, 0), (7, 0xF580, 0xF5A2, p3, 0x5A1, 0x5A0, 4)):
            for i in range(4):
                if not tstr2 >> (shift + i) & 1: continue
                cks = (self.mem[[tcra, tcra, tcrb, tcrb][i]] >> (4 * (i & 1))) & 7
                if not sel(cks): continue
                self.up('%d%d' % (ch, i), base + 2 * i, pclk, pk * sel(cks), [(base + 8 + 2 * i, tsr, i)], [base + 8 + 2 * i])
        # channel 8: down-counters DCNT8A-P while DST8x is set; OSF on underflow
        dstr = self.g(0xF666)
        if dstr:
            for i in range(16):
                if not dstr >> i & 1: continue
                cks = (self.mem[0x668] >> (4 if i >= 8 else 0)) & 7
                if not sel(cks): continue
                dec = self.counts('8%d' % i, pclk, p1 * sel(cks))
                if not dec: continue
                a = 0xF640 + 2 * i; v = self.g(a)
                if dec >= v:
                    self.s(a, 0); dstr &= ~(1 << i); self.flag(0xF66A, i)
                else: self.s(a, v - dec)
            self.mem[0x666:0x668] = dstr.to_bytes(2, 'big')
        # channel 11: TCNT11 with GR11A/B
        if tstr3 & 1 and sel(self.mem[0x5C8] & 7):
            grs = [(0xF5C2 + 2 * i, 0xF5CA, i) for i in range(2) if self.gr_compare(0xF5C6, i)]
            self.up('11', 0xF5C0, pclk, p1 * sel(self.mem[0x5C8] & 7), grs, (), (0xF5CA, 8))

    def trigger_ad(self, unit):
        self.events['A/D%d trigger' % unit] += 1
        if self.ad: self.ad.trigger(unit)

    @staticmethod
    def _irq_sources():
        """(TSR, TIER, bit, vector) for every ATU-II interrupt flag with an enable bit"""
        out = []
        def on(tsr, tier, bit, vec): out.append((tsr, tier, bit, vec))
        for i, v in enumerate((84, 86, 88, 90)): on(0xF42C, 0xF42E, i, v)
        on(0xF42C, 0xF42E, 4, 92)
        for i in range(8): on(0xF45E, 0xF462, i, 96 + i)
        on(0xF460, 0xF464, 0, 96)
        on(0xF45E, 0xF462, 8, 104); on(0xF460, 0xF464, 8, 104)
        for i in range(8): on(0xF62C, 0xF630, i, 108 + i); on(0xF62E, 0xF632, i, 108 + i)
        on(0xF62C, 0xF630, 8, 116); on(0xF62E, 0xF632, 8, 116)
        for i in range(4): on(0xF480, 0xF482, i, 120 + i)
        on(0xF480, 0xF482, 4, 124)
        for i in range(4): on(0xF480, 0xF482, 5 + i, 128 + i)
        on(0xF480, 0xF482, 9, 132)
        for i in range(4): on(0xF480, 0xF482, 10 + i, 136 + i)
        on(0xF480, 0xF482, 14, 140)
        for i in range(4): on(0xF522, 0xF524, i, 144 + i); on(0xF5A2, 0xF5A4, i, 148 + i)
        for i in range(16): on(0xF66A, 0xF66C, i, 152 + i)
        for i, v in enumerate((168, 169, 170, 171, 172, 174)): on(0xF69E, 0xF6A0, i, v)
        on(0xF5CA, 0xF5CC, 0, 184); on(0xF5CA, 0xF5CC, 1, 186); on(0xF5CA, 0xF5CC, 8, 187)
        return out

    def irqs(self):
        m = self.mem; out = set()
        if m[0x42D] & 0xE0: out.add(80)                       # ITV1/ITV2A/ITV2B (TSR0 bits 5-7)
        for ts, ti, bits in self._IRQ:
            x = ((m[ts] << 8) | m[ts + 1]) & ((m[ti] << 8) | m[ti + 1])
            if x:
                for bit, vec in bits:
                    if x >> bit & 1: out.add(vec)
        return sorted(out)


# ------------------------------------------------------------------------- HCAN-II (section 16)
class HCAN(Model):
    """Two HCAN-II channels (HCAN0 at 0xFFFFD000, HCAN1 at 0xFFFFD800), 32 mailboxes each.

    Modelled: MCR reset/halt/sleep requests and GSR status (reset state GSR3, halt/sleep GSR4,
    no transmission pending GSR2); IRR with write-1-to-clear flags and the flags that follow
    RXPR (IRR1), RFPR (IRR2), TXACK/ABACK (IRR8) and UMSR (IRR9); IMR; TXPR / TXCR / TXACK /
    ABACK / RXPR / RFPR / MBIMR / UMSR; mailboxes (ID, DLC, data, LAFM) kept as bytes.
    The bus: one frame at a time, FRAME_PCLK peripheral cycles each (about 220 us at 500 kbit/s;
    the bit timing in BCR is not used). Frames to the ECU come from .rx[ch] (filled by the
    virtual cable) and go to the receive mailbox with the highest number whose ID matches
    under its LAFM; frames the ECU sends go to .tx[ch] as (id, extended, data). No error
    counting (TEC/REC stay 0), no remote frames sent, no timestamps, no time-triggered mode.
    """
    lo, hi, name = 0xFFFFD000, 0xFFFFE000, 'HCAN'
    BASE = [0xFFFFD000, 0xFFFFD800]
    VEC = [(220, 221, 222, 223), (228, 229, 230, 231)]      # ERS, OVR, RM, SLE
    FRAME_PCLK = 4400                                        # 110 bits at 500 kbit/s, Pphi 20 MHz

    def __init__(self):
        super().__init__()
        self.mem = [bytearray(0x800), bytearray(0x800)]      # mailboxes and other registers, by offset
        self.mcr = [1, 1]; self.irr = [1, 1]; self.imr = [0xFFFF, 0xFFFF]
        self.txpr = [0, 0]; self.txack = [0, 0]; self.aback = [0, 0]; self.rxpr = [0, 0]
        self.rfpr = [0, 0]; self.mbimr = [0xFFFFFFFF, 0xFFFFFFFF]; self.umsr = [0, 0]
        self.busy = [0, 0]; self.inflight = [None, None]
        self.rx = [collections.deque(), collections.deque()]; self.tx = [[], []]
        self.dropped = [0, 0]

    # --- registers
    def gsr(self, c):
        m = self.mcr[c]
        return ((m & 1) << 3) | ((1 if m & 0x22 else 0) << 4) | ((1 if not self.txpr[c] else 0) << 2)
    def irr_read(self, c):
        mask = ~self.mbimr[c] & 0xFFFFFFFF
        v = self.irr[c] & ~0x0306
        if self.rxpr[c] & mask: v |= 2
        if self.rfpr[c] & mask: v |= 4
        if (self.txack[c] | self.aback[c]) & mask: v |= 0x100
        if self.umsr[c]: v |= 0x200
        return v

    def reg16(self, c, o):
        if o == 0x00: return self.mcr[c]
        if o == 0x02: return self.gsr(c)
        if o == 0x08: return self.irr_read(c)
        if o == 0x0A: return self.imr[c]
        if o == 0x0C: return 0                              # TEC/REC
        pair = {0x20: 'txpr', 0x28: None, 0x30: 'txack', 0x38: 'aback', 0x40: 'rxpr', 0x48: 'rfpr',
                0x50: 'mbimr', 0x58: 'umsr'}
        for base, name in pair.items():
            if o in (base, base + 2):
                v = getattr(self, name)[c] if name else 0
                return (v >> 16) & 0xFFFF if o == base else v & 0xFFFF
        return (self.mem[c][o] << 8) | self.mem[c][o + 1]

    def put16(self, c, o, v):
        if o == 0x00:
            old = self.mcr[c]; self.mcr[c] = v
            if (v & 1) and not (old & 1): self.irr[c] |= 1                    # reset entered
            if (v & 0x22) and not (old & 0x22) and not (v & 1): self.irr[c] |= 1   # halt/sleep entered
            return
        if o == 0x02 or o == 0x0C: return                                    # read only
        if o == 0x08: self.irr[c] &= ~(v & 0xFCF9); return                   # write 1 to clear
        if o == 0x0A: self.imr[c] = v; return
        for base in (0x20, 0x28, 0x30, 0x38, 0x40, 0x48, 0x50, 0x58):
            if o in (base, base + 2):
                bits = (v << 16) if o == base else v
                if base == 0x20: self.txpr[c] |= bits & ~1                    # mailbox 0 receives only
                elif base == 0x28:                                            # cancel
                    cancel = self.txpr[c] & bits & ~1
                    if isinstance(self.inflight[c], int): cancel &= ~(1 << self.inflight[c])
                    self.txpr[c] &= ~cancel; self.aback[c] |= cancel
                elif base == 0x50:
                    keep = 0xFFFF if o == base else 0xFFFF0000
                    self.mbimr[c] = (self.mbimr[c] & keep) | bits
                else:
                    name = {0x30: 'txack', 0x38: 'aback', 0x40: 'rxpr', 0x48: 'rfpr', 0x58: 'umsr'}[base]
                    getattr(self, name)[c] &= ~bits
                return
        self.mem[c][o] = v >> 8; self.mem[c][o + 1] = v & 0xFF

    def rd(self, a, n):
        if not self.lo <= a < self.hi: return None
        out = 0
        for i in range(n):
            x = a + i; c = (x - 0xFFFFD000) >> 11; o = (x - 0xFFFFD000) & 0x7FF
            w = self.reg16(c, o & ~1)
            out = (out << 8) | ((w >> 8) if not o & 1 else w & 0xFF)
        return out

    def wr(self, a, n, v):
        if not self.lo <= a < self.hi: return False
        i = 0
        while i < n:
            x = a + i; c = (x - 0xFFFFD000) >> 11; o = (x - 0xFFFFD000) & 0x7FF
            if not o & 1 and i + 1 < n:                                       # a whole word
                self.put16(c, o, (v >> 8 * (n - i - 2)) & 0xFFFF); i += 2; continue
            b = (v >> 8 * (n - i - 1)) & 0xFF
            if o >= 0x100: self.mem[c][o] = b                                 # mailbox bytes
            else:                                                             # half a register: merge
                w = self.reg16(c, o & ~1)
                w = (w & 0x00FF) | (b << 8) if not o & 1 else (w & 0xFF00) | b
                if (o & ~1) in (0x08, 0x30, 0x38, 0x40, 0x48, 0x58):          # flags: only the bits written
                    w = (b << 8) if not o & 1 else b
                self.put16(c, o & ~1, w)
            i += 1
        return True

    # --- mailboxes
    def mb(self, c, n): return 0x100 + 32 * n
    def mbw(self, c, o): return (self.mem[c][o] << 8) | self.mem[c][o + 1]
    def mbc(self, c, n): return (self.mem[c][self.mb(c, n) + 4]) & 7

    def frame_of(self, c, n):
        o = self.mb(c, n); w0, w1 = self.mbw(c, o), self.mbw(c, o + 2)
        ext = (w0 >> 2) & 1; std = (w0 >> 4) & 0x7FF
        ident = ((std << 18) | ((w0 & 3) << 16) | w1) if ext else std
        dlc = self.mem[c][o + 5] & 0xF
        return (ident, ext, bytes(self.mem[c][o + 8:o + 8 + min(dlc, 8)]))

    def arb(self, c, n):
        """bus arbitration order of a transmit mailbox: lower wins (base ID, then a standard frame
        before an extended one with the same base ID, then the extended part); ties: higher mailbox"""
        ident, ext, _ = self.frame_of(c, n)
        return ((ident >> 18) << 19 | 1 << 18 | (ident & 0x3FFFF)) if ext else (ident << 19), -n

    def accept(self, c, ident, ext, data):
        """store a received data frame in the highest-numbered matching receive mailbox"""
        if ext: w0 = (((ident >> 18) & 0x7FF) << 4) | 4 | ((ident >> 16) & 3); w1 = ident & 0xFFFF
        else: w0 = (ident & 0x7FF) << 4; w1 = 0
        for n in range(31, -1, -1):
            o = self.mb(c, n)
            if self.mbc(c, n) not in (2, 4, 5): continue
            m0, m1 = self.mbw(c, o), self.mbw(c, o + 2)
            l0, l1 = self.mbw(c, o + 0x10), self.mbw(c, o + 0x12)
            if (m0 >> 2) & 1 != ext: continue
            cmp0 = 0x7FF0 | (3 if ext else 0); cmp1 = 0xFFFF if ext else 0
            if (m0 ^ w0) & cmp0 & ~l0 or (m1 ^ w1) & cmp1 & ~l1: continue
            bit = 1 << n
            if self.rxpr[c] & bit:
                self.umsr[c] |= bit
                if self.mem[c][o + 4] & 0x20: return True                     # NMC = 1: keep the unread one
            self.mem[c][o] = w0 >> 8; self.mem[c][o + 1] = w0 & 0xFF          # LAFM: the ID received
            self.mem[c][o + 2] = w1 >> 8; self.mem[c][o + 3] = w1 & 0xFF
            self.mem[c][o + 5] = (self.mem[c][o + 5] & 0xF0) | len(data)
            self.mem[c][o + 8:o + 16] = bytes(data).ljust(8, b'\0')
            self.rxpr[c] |= bit
            return True
        return False

    def tick(self, pclk):
        for c in range(2):
            if self.mcr[c] & 0x23: continue                                   # reset, halt or sleep
            if self.busy[c] > 0:
                self.busy[c] -= pclk
                if self.busy[c] > 0: continue
                f = self.inflight[c]; self.inflight[c] = None
                if isinstance(f, tuple):
                    if not self.accept(c, *f): self.dropped[c] += 1
                elif f is not None:
                    bit = 1 << f
                    self.tx[c].append(self.frame_of(c, f))
                    self.txpr[c] &= ~bit; self.txack[c] |= bit
            if self.inflight[c] is None:
                if self.rx[c]:
                    self.inflight[c] = self.rx[c].popleft(); self.busy[c] = self.FRAME_PCLK
                elif self.txpr[c]:
                    if self.mcr[c] & 4: n = self.txpr[c].bit_length() - 1             # by mailbox number
                    else: n = min((n for n in range(32) if self.txpr[c] >> n & 1), key=lambda n: self.arb(c, n))
                    self.inflight[c] = n; self.busy[c] = self.FRAME_PCLK

    def irqs(self):
        out = []
        for c in range(2):
            act = self.irr_read(c) & ~self.imr[c]
            ers, ovr, rm, sle = self.VEC[c]
            if act & 0x0078: out.append(ers)
            if act & 0xFE81: out.append(ovr)
            if act & 0x0006: out.append(rm)
            if act & 0x0100: out.append(sle)
        return out
