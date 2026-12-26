"""SH72543R (SH7254R group) bus for the 2 MB Denso SI6T / Polestar ECUs (3E10, 13A200, 13T300).

On-chip flash 2 MB at 0, on-chip RAM 128 KB at 0xFFF80000 (both in sh2acore.dll directly), and
the peripheral registers (0xFFFE0000-0xFFFFFFFF) here. Register addresses and bits are from the
SH7254R Group User's Manual: Hardware (R01UH0480EJ0400, Rev.4.00).

Modelled: INTC (IPR01-IPR29, IBCR / IBNR shared with the core's register banks), CMT0/1,
RCAN-TL1 channels A and B (sh7058's HCAN model with the RCAN-TL1 mailbox layout), WDT (counted
only: it never resets the chip here). Everything else keeps what was written (stub) and every
access is counted with its PC, so the next register the code waits on shows up.

    python denso/sh7254.py IMAGE [milliseconds]

ATU-III crank / cam timing (timer A captures, timer B angle clock, timer C, timer D counters and the
wheel): atu3.py. By default these models run in C (sh7254hw.c, sh7254c.py); the Python here is the
reference (DENSO_HW=py). A change to a model goes into both, checked with hw_compare.py. Not modelled: timer D compare / one-shot outputs (injection, ignition), timers F, H, J.
"""
import collections, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import periph, sh2afast, atu3

FLASH_END = 0x200000
RAM0, RAM1 = 0xFFF80000, 0xFFFA0000
ICLK = 160_000_000          # CPU clock assumed (instructions per second); see the README
PCLK = 40_000_000           # peripheral clock: CMT0 at P/32 with CMCOR 1249 gives the 1 ms tick

# INTC: vectors of the modelled sources -> (IPR number, shift) (table 8.3 / 8.4)
VEC_IPR = {140: (5, 12), 144: (5, 8), 148: (5, 0)}
for n in range(6):                                                                  # ATU-E CMIEnm
    for m in range(4): VEC_IPR[288 + 4 * n + m] = ((14, 4 - 4 * n) if n < 2 else (15, 12 - 4 * (n - 2)))
DEI = [108 + 4 * n for n in range(8)]                                               # DMAC DEI0-7
for n in range(8): VEC_IPR[DEI[n]] = (3 + n // 4, 12 - 4 * (n % 4))
VEC_IPR[392] = (22, 12); VEC_IPR[396] = (22, 8)                                     # ADI0, ADI1
for n in range(6): VEC_IPR[368 + n] = (20, 12 if n < 4 else 8)                      # CMIG0-5
for i, v in enumerate((456, 457, 458, 459, 460, 461)): VEC_IPR[v] = (28, 12)        # RCAN_A
for i, v in enumerate((464, 465, 466, 467, 468, 469)): VEC_IPR[v] = (28, 8)         # RCAN_B
for i, v in enumerate((472, 473, 474, 475, 476, 477)): VEC_IPR[v] = (28, 4)         # RCAN_C
VEC_IPR.update(atu3.vec_ipr())                                                      # ATU-A ICIA / OVIA, ATU-B


def ipr_addr(n):
    return 0xFFFE0818 + 2 * (n - 1) if n <= 2 else 0xFFFE0C00 + 2 * (n - 3)


class INTC(periph.Model):
    lo, hi, name = 0xFFFE0800, 0xFFFE0C40, 'INTC'

    def __init__(self, bus):
        super().__init__()
        self.bus = bus; self.ipr = [0] * 30; self.sources = []; self.taken = collections.Counter()
        self.icr0 = self.icr1 = self.irqrr = 0
        self.sintr = [0] * 16                       # software interrupts SINT1-15: vector 108 - n, level n
        r = self.regs
        for n in range(1, 16):
            a = 0xFFFE0810 + (n - 1) if n <= 8 else 0xFFFE0828 + (n - 9)
            r.add(a, 1, (lambda n=n: self.sintr[n]), (lambda v, n=n: self.sintr.__setitem__(n, v & 1)))
        for n in range(1, 30):
            r.add(ipr_addr(n), 2, (lambda n=n: self.ipr[n]), (lambda v, n=n: self.ipr.__setitem__(n, v)))
        r.add(0xFFFE0800, 2, lambda: self.icr0, lambda v: setattr(self, 'icr0', v))
        r.add(0xFFFE0802, 2, lambda: self.icr1, lambda v: setattr(self, 'icr1', v))
        r.add(0xFFFE0806, 2, lambda: self.irqrr, lambda v: setattr(self, 'irqrr', self.irqrr & v))
        r.add(0xFFFE080C, 2, lambda: bus.cpu.s.ibcr, lambda v: setattr(bus.cpu.s, 'ibcr', v & 0xFFFE))
        r.add(0xFFFE080E, 2, lambda: bus.cpu.s.ibnr,
              lambda v: setattr(bus.cpu.s, 'ibnr', (v & 0xE000) | (bus.cpu.s.ibnr & 0xF)))

    def level(self, vec):
        n, sh = VEC_IPR.get(vec, (0, 0))
        return (self.ipr[n] >> sh) & 0xF if n else 0

    def pending(self):
        best = None
        for n in range(15, 0, -1):
            if self.sintr[n]: best = (n, 108 - n); break
        for m in self.sources:
            for v in m.irqs():
                lv = self.level(v)
                if lv and (best is None or lv > best[0] or (lv == best[0] and v < best[1])): best = (lv, v)
        return best


class CMT(periph.Model):
    lo, hi, name = 0xFFFEC000, 0xFFFEC030, 'CMT'
    DIV = (8, 32, 128, 512)

    def __init__(self):
        super().__init__()
        self.cmstr = 0; self.cmcr = [0, 0]; self.cmsr = [0, 0]; self.cnt = [0, 0]; self.cor = [0xFFFF, 0xFFFF]
        self.frac = [0, 0]; self.matches = [0, 0]; self.cmsr_read = [False, False]
        r = self.regs
        r.add(0xFFFEC000, 2, lambda: self.cmstr, lambda v: setattr(self, 'cmstr', v & 3))
        for c in range(2):
            b = 0xFFFEC010 + 0x10 * c
            r.add(b, 1, (lambda c=c: self.cmcr[c]), (lambda v, c=c: self.cmcr.__setitem__(c, v & 0x43)))
            r.add(b + 1, 1, (lambda c=c: self._rsr(c)), (lambda v, c=c: self._wsr(c, v)))
            r.add(b + 2, 2, (lambda c=c: self.cnt[c]), (lambda v, c=c: self.cnt.__setitem__(c, v)))
            r.add(b + 4, 2, (lambda c=c: self.cor[c]), (lambda v, c=c: self.cor.__setitem__(c, v)))

    def _rsr(self, c):
        if self.cmsr[c]: self.cmsr_read[c] = True
        return self.cmsr[c]

    def _wsr(self, c, v):
        if not v & 1 and self.cmsr_read[c]: self.cmsr[c] = 0; self.cmsr_read[c] = False

    def until(self, c):
        """peripheral cycles to channel c's next compare match, or None"""
        if not self.cmstr >> c & 1: return None
        d = self.DIV[self.cmcr[c] & 3]
        left = (self.cor[c] - self.cnt[c]) % 0x10000 + 1
        return left * d - self.frac[c]

    def tick(self, pclk):
        for c in range(2):
            if not self.cmstr >> c & 1: continue
            d = self.DIV[self.cmcr[c] & 3]
            self.frac[c] += pclk
            steps, self.frac[c] = divmod(self.frac[c], d)
            while steps:
                left = (self.cor[c] - self.cnt[c]) % 0x10000 + 1
                if steps >= left:
                    steps -= left; self.cnt[c] = 0; self.cmsr[c] = 1; self.matches[c] += 1
                else:
                    self.cnt[c] = (self.cnt[c] + steps) & 0xFFFF; steps = 0

    def irqs(self):
        return [v for c, v in ((0, 140), (1, 144)) if self.cmsr[c] and self.cmcr[c] & 0x40]


class WDT(periph.Model):
    """WTCR / WTCNT / WTSR / WRCR, written with the 0x5A / 0xA5 keys in the upper byte; kept and
    counted only (no counting, no reset)."""
    lo, hi, name = 0xFFFE0000, 0xFFFE0008, 'WDT'

    def __init__(self):
        super().__init__()
        self.v = [0, 0, 0, 0]; self.writes = collections.Counter()
        for i in range(4):
            self.regs.add(0xFFFE0000 + 2 * i, 2, (lambda i=i: self.v[i]), (lambda x, i=i: self._w(i, x)))

    def _w(self, i, x):
        self.writes[i] += 1; self.v[i] = x & 0xFF


class ATU(periph.Model):
    """ATU-III, the parts modelled so far: ATUENR (bit 0 TAE timer A, bit 1 PSCE prescalers,
    bits 2-9 timers B C D E F G H J), prescalers PSCR0-3 (clock-bus line n = P / (PSCRn + 1)),
    timer A's free-running counter TCNTA (32 bits, on the clock-bus line TCRA.CKSELA picks).
    The counter is worked out from the time when it is read. The other ATU registers are stubs."""
    lo, hi, name = 0xFFFFF000, 0xFFFFF240, 'ATU'

    def __init__(self, bus):
        super().__init__()
        self.bus = bus; self.enr = 0; self.pscr = [0, 0, 0, 0]; self.tcra = 0
        self.a_base = 0; self.a_t0 = 0                   # TCNTA = a_base + clock ticks since a_t0 (pclk)
        r = self.regs
        r.add(0xFFFFF000, 2, lambda: self.enr, self._enr)
        for i in range(4):
            r.add(0xFFFFF100 + 2 * i, 2, (lambda i=i: self.pscr[i]), (lambda v, i=i: self._psc(i, v)))
        r.add(0xFFFFF202, 1, lambda: self.tcra, self._tcra)
        r.add(0xFFFFF220, 4, self._tcnta, self._wtcnta)

    def now(self): return self.bus.cpu.s.icount * PCLK // ICLK

    def a_running(self): return (self.enr & 3) == 3 and (self.tcra & 7) < 4

    def _tcnta(self):
        return self.tcnta_at(self.now())

    def tcnta_at(self, t):
        """TCNTA at peripheral time t (t not before the last write)"""
        if not self.a_running(): return self.a_base
        div = self.pscr[self.tcra & 7] + 1
        return (self.a_base + (t - self.a_t0) // div) & 0xFFFFFFFF

    def _freeze(self):
        self.a_base = self._tcnta(); self.a_t0 = self.now()

    def _enr(self, v): self._freeze(); self.enr = v & 0x3FF; self.a_t0 = self.now()
    def _psc(self, i, v): self._freeze(); self.pscr[i] = v & 0x3FF; self.a_t0 = self.now()
    def _tcra(self, v): self._freeze(); self.tcra = v; self.a_t0 = self.now()
    def _wtcnta(self, v): self.a_base = v; self.a_t0 = self.now()


class TimerE(periph.Model):
    """ATU-III timer E: 6 subblocks (base 0xFFFFF800 + 0x40 n) of 4 PWM counters. Modelled: TSTRE
    (0xFFFFF700), SSTRE, TCRE (clock-bus line), PSCRE (1/1-1/8), CYLRE / DTRE, TCNTE counting up to
    CYLRE then to 1 with CMF set (TSRE bits 3-0), TIERE and the CMIEnm interrupts (vector 288 + 4n + m,
    IPR14 bits 7-4 / 3-0 for E0 / E1, IPR15 for E2-E5). Reload registers and pin outputs: stubs."""
    lo, hi, name = 0xFFFFF700, 0xFFFFF980, 'ATU-E'

    def __init__(self, atu):
        super().__init__()
        self.atu = atu; self.tstre = 0
        self.tcr = [0] * 6; self.tier = [0] * 6; self.rld = [0] * 6; self.tsr = [0] * 6; self.psc = [0] * 6
        self.sstr = [0] * 6; self.cyl = [[0] * 4 for _ in range(6)]; self.dtr = [[0] * 4 for _ in range(6)]
        self.crld = [[0] * 4 for _ in range(6)]; self.drld = [[0] * 4 for _ in range(6)]
        self.cnt = [[0] * 4 for _ in range(6)]; self.frac = [0] * 6; self.read1 = [0] * 6; self.matches = 0
        r = self.regs
        r.add(0xFFFFF700, 1, lambda: self.tstre, lambda v: setattr(self, 'tstre', v & 0x3F))
        for n in range(6):
            b = 0xFFFFF800 + 0x40 * n
            for off, arr, m in ((0, self.tcr, 7), (2, self.tier, 0xF), (3, self.rld, 0xFF), (8, self.psc, 7), (0xC, self.sstr, 0xF)):
                r.add(b + off, 1, (lambda a=arr, n=n: a[n]), (lambda v, a=arr, n=n, m=m: a.__setitem__(n, v & m)))
            r.add(b + 4, 1, (lambda n=n: self._rsr(n)), (lambda v, n=n: self._wsr(n, v)))
            for off, arr in ((0x10, self.cyl), (0x18, self.dtr), (0x20, self.crld), (0x28, self.drld), (0x30, self.cnt)):
                for m in range(4):
                    r.add(b + off + 2 * m, 2, (lambda a=arr, n=n, m=m: a[n][m]), (lambda v, a=arr, n=n, m=m: a[n].__setitem__(m, v)))

    def _rsr(self, n):
        self.read1[n] |= self.tsr[n]; return self.tsr[n]

    def _wsr(self, n, v):
        clr = self.read1[n] & ~v & 0xFF; self.tsr[n] &= ~clr; self.read1[n] &= ~clr

    def period(self, n):
        """peripheral cycles per count of subblock n, or None when it does not count"""
        a = self.atu
        if not (a.enr >> 5 & 1 and a.enr >> 1 & 1 and self.tstre >> n & 1): return None
        line = self.tcr[n]
        if line > 3: return None
        return (a.pscr[line] + 1) * (self.psc[n] + 1)

    def tick(self, pclk):
        for n in range(6):
            if not self.sstr[n]: continue
            d = self.period(n)
            if d is None: continue
            self.frac[n] += pclk
            steps, self.frac[n] = divmod(self.frac[n], d)
            if not steps: continue
            for m in range(4):
                if not self.sstr[n] >> m & 1: continue
                c, cy = self.cnt[n][m], self.cyl[n][m]
                if cy and c <= cy:
                    left = cy - c
                    if steps >= left:
                        rest = (steps - left) % cy if cy else 0
                        self.cnt[n][m] = 1 + rest if rest < cy else 1
                        self.tsr[n] |= 1 << m; self.matches += 1
                    else: self.cnt[n][m] = c + steps
                else:
                    v = c + steps
                    if v > 0xFFFF: self.tsr[n] |= 0x10 << m
                    self.cnt[n][m] = v & 0xFFFF

    def irqs(self):
        return [288 + 4 * n + m for n in range(6) for m in range(4) if (self.tsr[n] & self.tier[n]) >> m & 1]


class TimerG(periph.Model):
    """ATU-III timer G: 6 interval timers at 0xFFFFFE80 + 0x10 n (TCRG +0: clock-bus line 6-4, CMPOE 1,
    CMEG 0; TSRG +1: OVFG 1, CMFG 0; TCNTG +4; OCRG +6), TSTRG 0xFFFFFE01. TCNTG counts on its clock
    line; at OCRG it sets CMFG and restarts at 0. G4 / G5 compare matches start ADC_A / ADC_B scans
    (ADCSR.TRGE = 1, EXTRG = 0). CMIGn = vector 368 + n."""
    lo, hi, name = 0xFFFFFE00, 0xFFFFFEE0, 'ATU-G'

    def __init__(self, atu):
        super().__init__()
        self.atu = atu; self.adc = None; self.tstr = 0
        self.tcr = [0] * 6; self.tsr = [0] * 6; self.cnt = [0] * 6; self.ocr = [0xFFFF] * 6
        self.frac = [0] * 6; self.read1 = [0] * 6; self.matches = [0] * 6
        r = self.regs
        r.add(0xFFFFFE01, 1, lambda: self.tstr, lambda v: setattr(self, 'tstr', v & 0x3F))
        for n in range(6):
            b = 0xFFFFFE80 + 0x10 * n
            r.add(b, 1, (lambda n=n: self.tcr[n]), (lambda v, n=n: self.tcr.__setitem__(n, v & 0x73)))
            r.add(b + 1, 1, (lambda n=n: self._rsr(n)), (lambda v, n=n: self._wsr(n, v)))
            r.add(b + 4, 2, (lambda n=n: self.cnt[n]), (lambda v, n=n: self.cnt.__setitem__(n, v)))
            r.add(b + 6, 2, (lambda n=n: self.ocr[n]), (lambda v, n=n: self.ocr.__setitem__(n, v)))

    def _rsr(self, n):
        self.read1[n] |= self.tsr[n]; return self.tsr[n]

    def _wsr(self, n, v):
        clr = self.read1[n] & ~v & 3; self.tsr[n] &= ~clr; self.read1[n] &= ~clr

    def period(self, n):
        a = self.atu; line = self.tcr[n] >> 4 & 7
        if not (a.enr >> 7 & 1 and a.enr >> 1 & 1 and self.tstr >> n & 1) or line > 3: return None
        return a.pscr[line] + 1

    def until(self, n):
        d = self.period(n)
        if d is None: return None
        left = (self.ocr[n] - self.cnt[n]) % 0x10000 or 0x10000
        return left * d - self.frac[n]

    def tick(self, pclk):
        for n in range(6):
            d = self.period(n)
            if d is None: continue
            self.frac[n] += pclk
            steps, self.frac[n] = divmod(self.frac[n], d)
            while steps:
                left = (self.ocr[n] - self.cnt[n]) % 0x10000 or 0x10000
                if steps >= left:
                    steps -= left; self.cnt[n] = 0; self.tsr[n] |= 1; self.matches[n] += 1
                    if n >= 4 and self.adc is not None: self.adc.trigger(n - 4)
                else:
                    self.cnt[n] += steps; steps = 0

    def irqs(self):
        return [368 + n for n in range(6) if self.tsr[n] & 1 and self.tcr[n] & 1]


class Ports(periph.Model):
    """I/O ports: a read of a port register PxPR gives the board's pin levels on input pins and the
    data register on output pins (PxIOR bit 1). Every other port register is kept as written by the
    bus (no model). Ports A-C at 0xFFFE3800 + 0x80 k (DR +2, IOR +6, PR +0x1E); D-L at 0xFFFFC800 +
    0x10 k (DR +0, PR +2, IOR +0xC)."""
    lo, hi, name = 0xFFFE3800, 0xFFFFCC00, 'ports'
    PORTS = {'A': (0xFFFE3802, 0xFFFE3806, 0xFFFE381E), 'B': (0xFFFE3882, 0xFFFE3886, 0xFFFE389E),
             'C': (0xFFFE3902, 0xFFFE3906, 0xFFFE391E)}
    for _k, _b in zip('DEFGHJKL', (0xFFFFC800, 0xFFFFC810, 0xFFFFC820, 0xFFFFC830, 0xFFFFC850, 0xFFFFC860,
                                   0xFFFFC880, 0xFFFFC8A0)):
        PORTS[_k] = (_b, _b + 0xC, _b + 2)

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        for k, (dr, ior, pr) in self.PORTS.items():
            self.regs.add(pr, 2, (lambda k=k, dr=dr, ior=ior: self._pr(k, dr, ior)))

    def _pr(self, k, dr, ior):
        io = self.bus.io; d = io.get(dr, 0) << 8 | io.get(dr + 1, 0); o = io.get(ior, 0) << 8 | io.get(ior + 1, 0)
        return (self.bus.board.port(k, ~o & 0xFFFF) & ~o | d & o) & 0xFFFF

    def wr(self, a, n, v): return False


class RSPI(periph.Model):
    """RSPI channels A, B, C at 0xFFFFB000 + 0x800 n: SPCR +0, SPSR +3 (SPRF 7, SPTEF 5, MODF 2,
    OVRF 0; write 0 after reading 1 to clear), SPDR +4 (16 bits), the rest kept as written.
    A transfer starts when the code clears SPTEF with data in the buffer: SPTEF is back to 1 at once
    (data moved to the shift register) and SPRF comes XFER_INSNS instructions later with SPDR = what
    the device on that channel sent back (board.spi_dev[n](word) -> word; no device: 0, counted as
    an assumption)."""
    XFER_INSNS = 64
    lo, hi, name = 0xFFFFB000, 0xFFFFC020, 'RSPI'

    def __init__(self, board, now):
        super().__init__()
        self.now = now; self.done = [None] * 3
        self.board = board; self.spsr = [0x20] * 3; self.read1 = [0] * 3; self.rx = [0] * 3; self.tx = [None] * 3
        self.keep = {}; self.log = [collections.deque(maxlen=4000) for _ in range(3)]; self.count = [0] * 3
        r = self.regs
        for n in range(3):
            b = 0xFFFFB000 + 0x800 * n
            for off, size in ((0, 1), (1, 1), (2, 1), (8, 1), (9, 1), (0xA, 1), (0xC, 1), (0xD, 1), (0xE, 1)) + tuple((0x10 + 2 * i, 2) for i in range(8)):
                a = b + off; self.keep[a] = 0
                r.add(a, size, (lambda a=a: self.keep[a]), (lambda v, a=a: self.keep.__setitem__(a, v)))
            r.add(b + 3, 1, (lambda n=n: self._rsr(n)), (lambda v, n=n: self._wsr(n, v)))
            r.add(b + 4, 2, (lambda n=n: (self._finish(n), self.rx[n])[1]), (lambda v, n=n: self._wdr(n, v)))

    def _rsr(self, n):
        self._finish(n)
        self.read1[n] |= self.spsr[n]; return self.spsr[n]

    def _finish(self, n):
        d = self.done[n]
        if d is not None and self.now() >= d[0]:
            self.done[n] = None
            if self.spsr[n] & 0x80: self.spsr[n] |= 1                       # OVRF: SPDR not replaced
            else: self.rx[n] = d[1]; self.spsr[n] |= 0x80

    def _wsr(self, n, v):
        self._finish(n)
        clr = self.read1[n] & ~v & 0xA5; self.spsr[n] &= ~clr; self.read1[n] &= ~clr
        if not self.spsr[n] & 0x20 and self.tx[n] is not None: self._xfer(n)

    def _wdr(self, n, v):
        if self.spsr[n] & 0x20: self.tx[n] = v & 0xFFFF

    def _xfer(self, n):
        w = self.tx[n]; self.tx[n] = None
        f = getattr(self.board, 'spi_dev', {}).get(n)
        back = f(w) if f else 0
        if not f: self.board.seen[('RSPI%s no device, read' % 'ABC'[n], 0)] += 1
        self.log[n].append((w, back)); self.count[n] += 1
        self.done[n] = (self.now() + self.XFER_INSNS, back & 0xFFFF); self.spsr[n] |= 0x20


class ADC(periph.Model):
    """ADC_A (0xFFFFE800, AN0-AN27, data ADRD0 +0x3E, ADR0.. +0x40) and ADC_B (0xFFFFEC00, AN40-AN48,
    ADRD1 +0x3E, ADR40.. +0x40). Scan conversion: ADCSR.ADST 0 -> 1 converts the channels selected in
    ADANS0/1 (A) or ADANS3 (B), lowest first, SCAN_PCLK peripheral cycles a channel (+1 for the
    self-test when ADCER.DIAGM); at the end ADF = 1 (ADREF bit 0), ADI if ADIE, and a DMA request for
    the channels whose CHCR.RS is 1100 (A) / 1101 (B). ADCS = 1 repeats. Values: board.analog[AN] as
    12 bits, stored left-aligned (ADCER.ADRFMT 0) or right-aligned. Self-test (DIAGM): ADRD = the
    DIAGVAL voltage (01: 0, 10: 1/2, 11: full scale) with DIAGST = DIAGVAL. Interrupt conversion,
    addition mode and the ATU / external triggers are not modelled (counted in .unmodelled)."""
    lo, hi, name = 0xFFFFE800, 0xFFFFEC60, 'ADC'
    SCAN_PCLK = 56
    CHANS = (list(range(28)), list(range(40, 49)))

    def __init__(self, board, dmac):
        super().__init__()
        self.board = board; self.dmac = dmac
        self.csr = [0, 0]; self.ref = [0, 0]; self.read1 = [0, 0]; self.cer = [0, 0]; self.ans = [0, 0]
        self.adr = [[0] * 29, [0] * 10]; self.busy = [None, None]; self.scans = [0, 0]
        self.keep = {}; self.unmodelled = collections.Counter()
        r = self.regs
        for u, b in ((0, 0xFFFFE800), (1, 0xFFFFEC00)):
            r.add(b, 1, (lambda u=u: self.csr[u]), (lambda v, u=u: self._wcsr(u, v)))
            r.add(b + 2, 1, (lambda u=u: self._rref(u)), (lambda v, u=u: self._wref(u, v)))
            r.add(b + 0x30, 2, (lambda u=u: self.cer[u]), (lambda v, u=u: self.cer.__setitem__(u, v & 0x8F81)))
            for i in range(len(self.adr[u])):
                r.add(b + 0x3E + 2 * i, 2, (lambda u=u, i=i: self.adr[u][i]))
            regs = ((4, 2), (6, 2), (8, 2), (0xA, 2), (0xC, 2), (0x1C, 1), (0x1E, 1)) if u == 0 else \
                   ((0x10, 1), (0x12, 1), (0x14, 1), (0x16, 1), (0x18, 1), (0x1C, 1), (0x1E, 1))
            for off, size in regs:
                a = b + off; self.keep[a] = 0
                r.add(a, size, (lambda a=a: self.keep[a]), (lambda v, a=a: self._wkeep(a, v)))
        r.add(0xFFFFE820, 2, lambda: self.ans[0] & 0xFFFF, lambda v: self._wans(0, (self.ans[0] & ~0xFFFF) | v))
        r.add(0xFFFFE822, 2, lambda: self.ans[0] >> 16, lambda v: self._wans(0, (self.ans[0] & 0xFFFF) | (v & 0xFFF) << 16))
        r.add(0xFFFFEC20, 2, lambda: self.ans[1], lambda v: self._wans(1, v & 0x1FF))

    def _wkeep(self, a, v):
        self.keep[a] = v
        if v and (a & 0xFF) in (0x04, 0x0A, 0x10, 0x16): self.unmodelled[('interrupt conversion reg %X' % a, v)] += 1

    def _wans(self, u, v): self.ans[u] = v

    def _rref(self, u):
        self.read1[u] |= self.ref[u] & 1; return self.ref[u]

    def _wref(self, u, v):
        if self.read1[u] and not v & 1: self.ref[u] &= ~1; self.read1[u] = 0

    def _wcsr(self, u, v):
        old = self.csr[u]; self.csr[u] = v & 0xD3
        if v & 3 == 3: self.unmodelled[('ADC%s external trigger' % 'AB'[u], v)] += 1
        if v & 0x80 and not old & 0x80: self._start(u)
        elif not v & 0x80 and old & 0x80: self.busy[u] = None; self.ref[u] &= ~0x80

    def _start(self, u):
        n = bin(self.ans[u]).count('1') + (1 if self.cer[u] & 0x800 else 0)
        self.busy[u] = max(1, n) * self.SCAN_PCLK; self.ref[u] |= 0x80

    def trigger(self, u):
        """a timer G4 / G5 compare match"""
        if (self.csr[u] & 3) == 2 and self.busy[u] is None: self._start(u)

    def _value(self, u, i):
        v = self.board.analog[self.CHANS[u][i]] & 0xFFF
        return v if self.cer[u] & 0x8000 else v << 4

    def _finish(self, u):
        for i in range(len(self.CHANS[u])):
            if self.ans[u] >> i & 1: self.adr[u][1 + i] = self._value(u, i)
        if self.cer[u] & 0x800:
            dv = self.cer[u] >> 8 & 3
            volt = {1: 0, 2: 0x800, 3: 0xFFF}.get(dv, 0)
            self.adr[u][0] = ((volt if self.cer[u] & 0x8000 else volt << 4) & ~3) | dv
        self.scans[u] += 1
        self.ref[u] |= 1
        if self.dmac.request(0xC + u): self.ref[u] &= ~1                 # the DMA read the data: ADF cleared
        if self.csr[u] & 0x40 and self.csr[u] & 0x80: self._start(u)
        else:
            self.busy[u] = None; self.ref[u] &= ~0x80
            if not self.csr[u] & 2: self.csr[u] &= ~0x80

    def tick(self, pclk):
        for u in range(2):
            if self.busy[u] is None: continue
            self.busy[u] -= pclk
            if self.busy[u] <= 0: self._finish(u)

    def tick_dma(self):
        """a scan end still waiting for its DMA channel (TE not yet cleared): retry"""
        for u in range(2):
            if self.ref[u] & 1 and self.dmac.request(0xC + u): self.ref[u] &= ~1

    def irqs(self):
        # with a DMA channel selecting this converter (RS 1100 / 1101, DE = 1) the scan end goes to the
        # DMAC as a transfer request, not to the CPU
        return [v for u, v in ((0, 392), (1, 396)) if self.ref[u] & 1 and self.csr[u] & 0x10
                and not self.dmac.selects(0xC + u)]


class DMAC(periph.Model):
    """DMAC channels 0-7 at 0xFFFE1000 + 0x10 n (SAR, DAR, DMATCR, CHCR), CHFR / TEMSK at +0x8C / +0x8E,
    reload registers RSAR / RDAR / RDMATCR at +0x100 (ARCR / RARCR at +0x10C / +0x10E for 4-7), DMAOR
    0xFFFE1200, DMAFR 0xFFFE1204. A request from a peripheral (RS 1001-1101) or auto request (RS 0100,
    at DE = 1) runs the transfer at once: TC 00 one unit, 01 ARCR units, 10 DMATCR units. DMATCR = 0
    sets TE (CHFR bit 0) and with RLD1 reloads SAR / DAR / DMATCR. The extension resource selector
    (RS 1000), burst timing and the integer-to-float conversion are not modelled (counted)."""
    lo, hi, name = 0xFFFE1000, 0xFFFE1210, 'DMAC'

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.sar = [0] * 8; self.dar = [0] * 8; self.tcr = [0] * 8; self.chcr = [0] * 8; self.chfr = [0] * 8
        self.temsk = [0] * 8; self.rsar = [0] * 8; self.rdar = [0] * 8; self.rtcr = [0] * 8
        self.arcr = [0] * 8; self.rarcr = [0] * 8; self.read1 = [0] * 8
        self.dmaor = 0; self.dmafr = 0; self.done = [0] * 8; self.unmodelled = collections.Counter()
        r = self.regs
        for n in range(8):
            b = 0xFFFE1000 + 0x10 * n
            for off, arr in ((0, self.sar), (4, self.dar), (8, self.tcr)):
                r.add(b + off, 4, (lambda a=arr, n=n: a[n]), (lambda v, a=arr, n=n: a.__setitem__(n, v)))
            r.add(b + 0xC, 4, (lambda n=n: self.chcr[n]), (lambda v, n=n: self._wchcr(n, v)))
            r.add(b + 0x8C, 1, (lambda n=n: self._rchfr(n)), (lambda v, n=n: self._wchfr(n, v)))
            r.add(b + 0x8E, 2, (lambda n=n: self.temsk[n]), (lambda v, n=n: self.temsk.__setitem__(n, v)))
            for off, arr in ((0x100, self.rsar), (0x104, self.rdar), (0x108, self.rtcr)):
                r.add(b + off, 4, (lambda a=arr, n=n: a[n]), (lambda v, a=arr, n=n: a.__setitem__(n, v)))
            if n >= 4:
                r.add(b + 0x10C, 2, (lambda n=n: self.arcr[n]), (lambda v, n=n: self.arcr.__setitem__(n, v)))
                r.add(b + 0x10E, 2, (lambda n=n: self.rarcr[n]), (lambda v, n=n: self.rarcr.__setitem__(n, v)))
        r.add(0xFFFE1200, 2, lambda: self.dmaor, lambda v: setattr(self, 'dmaor', v))
        r.add(0xFFFE1204, 1, lambda: self.dmafr, lambda v: setattr(self, 'dmafr', self.dmafr & v))

    def _rchfr(self, n):
        self.read1[n] |= self.chfr[n]; return self.chfr[n]

    def _wchfr(self, n, v):
        clr = self.read1[n] & ~v & 0x11; self.chfr[n] &= ~clr; self.read1[n] &= ~clr

    def _wchcr(self, n, v):
        old = self.chcr[n]; self.chcr[n] = v
        if v & 1 and not old & 1 and (v >> 8 & 0xF) == 4: self.run(n)
        if v & 1 and (v >> 8 & 0xF) == 8: self.unmodelled[('DMA%d extension resource selector' % n, v)] += 1

    def ready(self, n):
        return self.chcr[n] & 1 and self.dmaor & 1 and not self.chfr[n] & 1 and not self.dmafr & 6

    def selects(self, rs):
        return any((self.chcr[n] >> 8 & 0xF) == rs and self.chcr[n] & 1 for n in range(8))

    def request(self, rs):
        """a transfer request from resource rs; True when a channel took it"""
        took = False
        for n in range(8):
            if (self.chcr[n] >> 8 & 0xF) == rs and self.ready(n): self.run(n); took = True
        return took

    def run(self, n):
        c = self.chcr[n]; size = (1, 2, 4, 16)[c >> 3 & 3]
        if c & (1 << 24): self.unmodelled[('DMA%d integer to float' % n, c)] += 1
        tc = c >> 30 & 3
        units = 1 if tc == 0 else (self.arcr[n] or 0x10000) if tc == 1 else (self.tcr[n] or 1 << 24)
        sm, dm = c >> 12 & 3, c >> 14 & 3
        step = lambda mode: size if mode == 1 else -size if mode == 2 else 0
        for _ in range(units):
            for k in range(0, size, 4 if size == 16 else size):
                w = min(size, 4)
                self.bus.mem_wr(self.dar[n] + k, w, self.bus.mem_rd(self.sar[n] + k, w))
            self.sar[n] = (self.sar[n] + step(sm)) & 0xFFFFFFFF
            self.dar[n] = (self.dar[n] + step(dm)) & 0xFFFFFFFF
            self.tcr[n] = (self.tcr[n] - 1) & 0xFFFFFF
            if tc == 1: self.arcr[n] = (self.arcr[n] - 1) & 0xFFFF
            if self.tcr[n] == 0: break
        self.done[n] += 1
        if self.tcr[n] == 0:
            self.chfr[n] |= 1
            if c & (1 << 28): self.sar[n], self.dar[n], self.tcr[n] = self.rsar[n], self.rdar[n], self.rtcr[n]
        if tc == 1 and self.arcr[n] == 0 and c >> 26 & 3:
            if c >> 26 & 2: self.sar[n] = self.rsar[n]
            if c >> 26 & 1: self.dar[n] = self.rdar[n]
            self.arcr[n] = self.rarcr[n]

    def irqs(self):
        return [DEI[n] for n in range(8) if self.chfr[n] & 1 and self.chcr[n] & 4]


class FCU(periph.Model):
    """Flash controller (FCU) with the 128 KB data flash ("EEPROM", 16 blocks of 8 KB at 0x80100000)
    and the 8 KB FCU RAM (0x80FF8000). Registers 0xFFFFA800-0xFFFFA91F. EEPROM commands (FENTRYR =
    H'0080, written to the EEPROM area): H'FF normal, H'70 status read, H'71 + H'D0 blank check (FMODR.
    FRDMD = 1; EEPBCCNT: 8 bytes at BCADR or the whole block) -> EEPBCSTAT, H'E8 N WA WD1..WDN H'D0
    program (N = 4 or 64 words), H'20 + H'D0 block erase, H'50 status clear, H'B0 / H'D0 suspend /
    resume (taken, no effect). Each P/E command keeps FRDY = 0 for BUSY_INSNS instructions. Commands
    to the code flash (FENTRYR H'0001 / H'0002, writes at 0x80800000) are counted and refused with
    ILGLERR: the emulator never changes its program flash."""
    lo, hi, name = 0xFFFFA800, 0xFFFFA920, 'FCU'
    EEP, EEP_END = 0x80100000, 0x80120000
    FRAM, FRAM_END = 0x80FF8000, 0x80FFA000
    ROM_PE, ROM_PE_END = 0x80800000, 0x80A00000   # user-MAT (code flash) P/E window, linear mirror of 0..0x1FFFFF
    BUSY_INSNS = 400

    def __init__(self, now, eeprom=None, code=None):
        super().__init__()
        self.now = now
        # code: the Bus program-flash bytearray (shared by pointer with the C core). Code-flash P/E is
        # refused unless DENSO_FLASH_WRITE is set (emulator-only flash-dev harness); the real ECU never
        # self-programs its own ROM, so this is OFF by default and leaves every existing run identical.
        self.code = code
        self.allow_code = os.environ.get('DENSO_FLASH_WRITE', '') not in ('', '0', 'no', 'off')
        self.code_writes = []                                              # (op, off, size) log, harness only
        self.eep = bytearray(eeprom[:0x20000].ljust(0x20000, b'\xff')) if eeprom else bytearray(b'\xff' * 0x20000)
        self.fram = bytearray(0x2000)
        self.keep = {}; self.stat0 = 0x80; self.stat1 = 0; self.entry = 0; self.bcstat = 0; self.busy_until = 0
        self.fmodr = 0; self.state = None; self.prog = None; self.cmd = (0, 0)
        self.log = collections.Counter(); self.writes = []                 # (command, address) counts
        r = self.regs
        for a, size in ((0xFFFFA800, 1), (0xFFFFA810, 1), (0xFFFFA811, 1), (0xFFFFA820, 2), (0xFFFFA840, 2),
                        (0xFFFFA842, 2), (0xFFFFA850, 2), (0xFFFFA852, 2), (0xFFFFA854, 2), (0xFFFFA904, 2),
                        (0xFFFFA90C, 1), (0xFFFFA918, 2), (0xFFFFA91A, 2)):
            self.keep[a] = 0
            r.add(a, size, (lambda a=a: self.keep[a]), (lambda v, a=a, size=size: self._wkeep(a, size, v)))
        r.add(0xFFFFA802, 1, lambda: self.fmodr, lambda v: setattr(self, 'fmodr', v & 0x10))
        r.add(0xFFFFA900, 1, self._rstat0)
        r.add(0xFFFFA901, 1, lambda: self.stat1)
        r.add(0xFFFFA902, 2, lambda: self.entry, self._wentry)
        r.add(0xFFFFA906, 2, lambda: 0, self._wreset)
        r.add(0xFFFFA90A, 2, lambda: self.cmd[0] << 8 | self.cmd[1])
        r.add(0xFFFFA91C, 2, lambda: 0)
        r.add(0xFFFFA91E, 2, lambda: self.bcstat)
        self._bytewrite = False

    def _wkeep(self, a, size, v):
        self.keep[a] = v & 0xFF if size == 2 and a in (0xFFFFA820, 0xFFFFA840, 0xFFFFA842, 0xFFFFA850, 0xFFFFA852, 0xFFFFA854, 0xFFFFA904) else v

    def ready(self): return self.now() >= self.busy_until

    def _rstat0(self):
        return (self.stat0 & 0x7F) | (0x80 if self.ready() else 0)

    def _wentry(self, v):
        if (v >> 8) == 0xAA and self.ready():
            self.entry = 0 if self.entry else v & 0x9B
            if self.entry not in (0, 1, 2, 0x80): self.stat0 |= 0x40
        else: self.entry = 0
        self.state = None

    def _wreset(self, v):
        if (v >> 8) == 0xCC and v & 1:
            self.stat0 = 0x80; self.stat1 = 0; self.entry = 0; self.bcstat = 0; self.state = None; self.busy_until = 0

    def handles(self, a):
        return (self.EEP <= a < self.EEP_END or self.FRAM <= a < self.FRAM_END
                or (self.allow_code and self.code is not None and self.ROM_PE <= a < self.ROM_PE_END))

    @staticmethod
    def _rom_block(off):
        """SH72543R user-MAT erase block containing ROM offset `off` -> (block base, block size).
        EB00-07 8 KB (0-0xFFFF), EB08-16 64 KB (0x10000-0x9FFFF), EB17-27 128 KB (0xA0000-0x1FFFFF)."""
        off &= 0x1FFFFF
        if off < 0x10000:  return (off & ~0x1FFF, 0x2000)
        if off < 0xA0000:  return (off & ~0xFFFF, 0x10000)
        return (off & ~0x1FFFF, 0x20000)

    def mem_rd(self, a, n):
        if self.ROM_PE <= a < self.ROM_PE_END:                            # blank-check / verify reads of the P/E window
            o = a - self.ROM_PE
            return int.from_bytes(self.code[o:o + n], 'big') if self.code is not None else (1 << 8 * n) - 1
        if self.FRAM <= a < self.FRAM_END: return int.from_bytes(self.fram[a - self.FRAM:a - self.FRAM + n], 'big')
        return int.from_bytes(self.eep[a - self.EEP:a - self.EEP + n], 'big')

    def mem_wr(self, a, n, v):
        if self.FRAM <= a < self.FRAM_END:
            self.fram[a - self.FRAM:a - self.FRAM + n] = (v & ((1 << 8 * n) - 1)).to_bytes(n, 'big'); return
        self.command(a, n, v)

    def _busy(self): self.busy_until = self.now() + self.BUSY_INSNS

    def command(self, a, n, v):
        code = self.entry in (1, 2)                                        # ROM (user-MAT) P/E vs EEPROM P/E (0x80)
        ok = (self.entry == 0x80) or (code and self.allow_code and self.code is not None)
        if not ok or self.stat0 & 0x70 and v != 0x50:
            if not ok: self.stat0 |= 0x40
            self.log[('refused', v if n == 1 else -1)] += 1; return
        buf = self.code if code else self.eep
        base = self.ROM_PE if code else self.EEP
        st = self.state
        if st is None:
            d = v & 0xFF; self.cmd = (d, self.cmd[0])
            if d in (0xFF, 0x70, 0xB0, 0xD0): self.log[('cmd %02X' % d,)] += 1
            elif d == 0x50: self.stat0 &= 0x80; self.log[('cmd 50',)] += 1
            elif d == 0x71: self.state = ('bc',) if self.fmodr & 0x10 else None
            elif d == 0xE8: self.state = ('pcount',)
            elif d == 0x20: self.state = ('erase',)
            else: self.stat0 |= 0x40; self.log[('illegal', d)] += 1
            return
        self.state = None
        off = a - base
        if st[0] == 'bc':
            if v & 0xFF != 0xD0: self.stat0 |= 0x40; return
            bbase, bsize = self._rom_block(off) if code else (off & ~0x1FFF, 0x2000)
            cnt = self.keep[0xFFFFA91A]
            area = buf[bbase:bbase + bsize] if cnt & 1 else buf[bbase + (cnt & 0x1FF8):bbase + (cnt & 0x1FF8) + 8]
            self.bcstat = 0 if all(b == 0xFF for b in area) else 1
            self.log[('blank check', bbase, cnt & 1)] += 1; self._busy()
        elif st[0] == 'erase':
            if v & 0xFF != 0xD0: self.stat0 |= 0x40; return
            bbase, bsize = self._rom_block(off) if code else (off & ~0x1FFF, 0x2000)
            buf[bbase:bbase + bsize] = b'\xff' * bsize
            if code: self.code_writes.append(('erase', bbase, bsize)); self.log[('code erase', bbase)] += 1
            else: self.log[('erase', bbase)] += 1; self.writes.append(('erase', bbase))
            self._busy()
        elif st[0] == 'pcount':
            cnt = v & 0xFF
            if cnt not in ((4, 0x40, 0x80) if code else (4, 0x40)): self.stat0 |= 0x40; return
            self.state = ('pdata', cnt, None, [])
        elif st[0] == 'pdata':
            _, cnt, wa, words = st
            if len(words) < cnt:
                if wa is None: wa = off
                words.append(v & 0xFFFF)
                self.state = ('pdata', cnt, wa, words); return
            if v & 0xFF != 0xD0: self.stat0 |= 0x40; return
            wa &= ~(2 * cnt - 1)
            data = b''.join(w.to_bytes(2, 'big') for w in words)
            old = buf[wa:wa + len(data)]
            if any(b != 0xFF for b in old): self.log[('program over data', wa)] += 1
            buf[wa:wa + len(data)] = bytes(x & y for x, y in zip(old, data))
            if code: self.code_writes.append(('program', wa, len(data))); self.log[('code program', len(data))] += 1
            else: self.log[('program', len(data))] += 1; self.writes.append(('program', wa, bytes(data)))
            self._busy()


class RCAN(periph.HCAN):
    """RCAN-TL1 channels A (0xFFFFD000) and B (0xFFFFD800): the registers as sh7058's HCAN-II
    model; mailboxes at +0x100 + 0x20 n laid out as RCAN-TL1 has them: CONTROL0 (IDE 15, RTR 14,
    STDID 12-2, EXTID 17-16 in 1-0; EXTID 15-0), LAFM at +4, data at +8, CONTROL1 at +0x10 (NMC 13,
    MBC 10-8, DLC 3-0). MBC 0 / 1 transmit, 2 / 3 receive, 7 inactive."""
    VEC = [(456, 457, 458, 460), (464, 465, 466, 468)]

    def mbc(self, c, n): return self.mem[c][self.mb(c, n) + 0x10] & 7

    def frame_of(self, c, n):
        o = self.mb(c, n); w0, w1 = self.mbw(c, o), self.mbw(c, o + 2)
        ext = w0 >> 15 & 1; std = (w0 >> 2) & 0x7FF
        ident = ((std << 18) | ((w0 & 3) << 16) | w1) if ext else std
        dlc = self.mem[c][o + 0x11] & 0xF
        return (ident, ext, bytes(self.mem[c][o + 8:o + 8 + min(dlc, 8)]))

    def accept(self, c, ident, ext, data):
        if ext: w0 = 0x8000 | (((ident >> 18) & 0x7FF) << 2) | ((ident >> 16) & 3); w1 = ident & 0xFFFF
        else: w0 = (ident & 0x7FF) << 2; w1 = 0
        for n in range(31, -1, -1):
            o = self.mb(c, n)
            if self.mbc(c, n) not in (2, 3): continue
            m0, m1 = self.mbw(c, o), self.mbw(c, o + 2)
            l0, l1 = self.mbw(c, o + 4), self.mbw(c, o + 6)
            if m0 >> 15 & 1 != ext: continue
            cmp0 = 0x1FFC | (3 if ext else 0); cmp1 = 0xFFFF if ext else 0
            if (m0 ^ w0) & cmp0 & ~l0 or (m1 ^ w1) & cmp1 & ~l1: continue
            bit = 1 << n
            if self.rxpr[c] & bit:
                self.umsr[c] |= bit
                if self.mem[c][o + 0x10] & 0x20: return True               # NMC = 1: keep the unread one
            self.mem[c][o] = (self.mem[c][o] & 0x40) | (w0 >> 8); self.mem[c][o + 1] = w0 & 0xFF
            self.mem[c][o + 2] = w1 >> 8; self.mem[c][o + 3] = w1 & 0xFF
            self.mem[c][o + 0x11] = (self.mem[c][o + 0x11] & 0xF0) | len(data)
            self.mem[c][o + 8:o + 16] = bytes(data).ljust(8, b'\0')
            self.rxpr[c] |= bit
            return True
        return False


class Bus:
    def __init__(self, image, board=None, eeprom=None):
        self.flash = bytearray(image[:FLASH_END].ljust(FLASH_END, b'\xff'))
        self.ram = bytearray(RAM1 - RAM0)
        self.io = {}
        self.board = board or periph.Board()
        self.cpu = None
        self.intc = INTC(self); self.cmt = CMT(); self.wdt = WDT(); self.rcan = RCAN(); self.atu = ATU(self)
        self.atue = TimerE(self.atu); self.rspi = RSPI(self.board, lambda: self.cpu.s.icount)
        self.dmac = DMAC(self); self.adc = ADC(self.board, self.dmac)
        self.fcu = FCU(lambda: self.cpu.s.icount, eeprom, code=self.flash)
        self.atug = TimerG(self.atu); self.atug.adc = self.adc
        self.pclk_hz = PCLK
        self.atub = atu3.TimerB(self.atu); self.atua = atu3.TimerA(self.atu, self.atub)
        self.atuc = atu3.TimerC(self.atu, self.atub); self.atud = atu3.TimerD(self.atu, self.atub)
        self.engine = atu3.Engine(self)
        self.atuf = atu3.TimerF(self.atu, self.atub)
        self.ports = Ports(self)
        self.plants = []                           # outside-world models ticked with the peripherals (afsensor.py)
        self.models = [self.intc, self.cmt, self.wdt, self.rcan, self.atua, self.atu, self.atub, self.atuc, self.atud, self.atue, self.atuf, self.atug, self.rspi, self.dmac, self.adc, self.fcu, self.ports]          # ports last: its range spans the others; atua before atu (it takes F204-F23F)
        self.intc.sources = [m for m in self.models if m is not self.intc]
        self.log = collections.Counter()           # (pc, addr, size, 'r'/'w') -> count
        self.first = {}
        self.unmapped = collections.Counter()

    def _pc(self): return self.cpu.s.pc if self.cpu else 0

    def model(self, a):
        try: return self._mcache[a]             # the models' ranges never change: look each address up once
        except KeyError: pass
        except AttributeError: self._mcache = {}
        m = next((m for m in self.models if m.lo <= a < m.hi), None)
        self._mcache[a] = m
        return m

    def _rd(self, a, n):
        if a >= 0xFFF00000:
            m = self.model(a)
            v = m.rd(a, n) if m else None
            if v is None: v = int.from_bytes(bytes(self.io.get(a + i, 0) for i in range(n)), 'big')
            k = (self._pc(), a, n, 'r'); self.log[k] += 1; self.first.setdefault(k, v)
            return v
        if self.fcu.handles(a): return self.fcu.mem_rd(a, n)
        self.unmapped[("r", a & ~0xFFF, self._pc())] += 1
        return 0

    def _wr(self, a, n, v):
        if a >= 0xFFF00000:
            k = (self._pc(), a, n, 'w'); self.log[k] += 1; self.first.setdefault(k, v)
            m = self.model(a)
            if m is not None and m.wr(a, n, v): return
            for i, byte in enumerate(v.to_bytes(n, 'big')): self.io[a + i] = byte
            return
        if self.fcu.handles(a): self.fcu.mem_wr(a, n, v); return
        self.unmapped[("w", a & ~0xFFF, self._pc())] += 1

    def tick(self, pclk):
        for m in self.models: m.tick(pclk)
        self.adc.tick_dma()
        for p in self.plants: p.tick(pclk)

    def mem_rd(self, a, n):
        """a read by a bus master other than the CPU (DMAC): not logged"""
        if a + n <= FLASH_END: return int.from_bytes(self.flash[a:a + n], 'big')
        if RAM0 <= a and a + n <= RAM1: return int.from_bytes(self.ram[a - RAM0:a - RAM0 + n], 'big')
        if self.fcu.handles(a): return self.fcu.mem_rd(a, n)
        m = self.model(a)
        v = m.rd(a, n) if m else None
        return v if v is not None else int.from_bytes(bytes(self.io.get(a + i, 0) for i in range(n)), 'big')

    def mem_wr(self, a, n, v):
        if RAM0 <= a and a + n <= RAM1: self.ram[a - RAM0:a - RAM0 + n] = (v & ((1 << 8 * n) - 1)).to_bytes(n, 'big'); return
        if self.fcu.handles(a): self.fcu.mem_wr(a, n, v); return
        m = self.model(a)
        if m is not None and m.wr(a, n, v): return
        for i, byte in enumerate((v & ((1 << 8 * n) - 1)).to_bytes(n, 'big')): self.io[a + i] = byte


APP_ENTRY = 0x1FFEF8        # application header: the entry the boot jumps to (0x220F8 in 13A200 / 3E10 / 13T300)
BOOT_SP = 0xFFF87FD0        # the boot's stack pointer (13A200 reset vector)


class Chip:
    """The CPU and the bus, run in steps up to the next peripheral event (max `chunk`). hw: the
    peripherals and this loop in C (sh7254hw.c, sh7254c.py; the default), or False for the Python
    models here, the reference (also DENSO_HW=py in the environment)."""
    def __init__(self, image, board=None, chunk=4096, eeprom=None, hw=None):
        self.hw = os.environ.get('DENSO_HW', 'c') != 'py' if hw is None else hw
        if self.hw:
            import sh7254c
            self.bus = sh7254c.CBus(image, board, eeprom)
        else: self.bus = Bus(image, board, eeprom)
        self.cpu = sh2afast.CSH2A(self.bus)
        if self.hw: self.bus.attach(self.cpu)
        self.cpu.reset()
        if image[:4] == b'\xff' * 4 and len(image) >= APP_ENTRY + 4:
            # boot block erased (3E10 / 13T300 reads): start where the boot hands over to the
            # application, at the address in the application header, with the boot's stack
            self.cpu.pc = int.from_bytes(image[APP_ENTRY:APP_ENTRY + 4], 'big'); self.cpu.r[15] = BOOT_SP
        self.chunk = chunk; self.taken = self.bus.intc.taken

    def run(self, n):
        if self.hw: self.bus.run(n, self.chunk); return
        cpu, bus = self.cpu, self.bus; end = cpu.icount + n
        while cpu.icount < end:
            k = min(self.chunk, end - cpu.icount)
            for u in [bus.cmt.until(c) for c in range(2)] + [bus.atug.until(n) for n in range(6)] + [bus.engine.until(bus.atu.now())] + [bus.atuc.until(n, bus.atu.now()) for n in range(5)]:
                if u is not None: k = max(1, min(k, u * ICLK // PCLK))
            t0 = cpu.icount
            cpu.run(k)
            ran = cpu.icount - t0
            bus.board.now = cpu.icount
            bus.engine.advance(bus.atu.now())
            bus.tick(ran * PCLK // ICLK)
            p = bus.intc.pending()
            if p and cpu.interrupt(p[1], p[0]): self.taken[p[1]] += 1


def regnames():
    p = os.path.join(HERE, 'docs', 'sh7254r_regs.json')
    return json.load(open(p)) if os.path.exists(p) else {}


def name_of(R, a):
    for k in range(4):
        r = R.get('%08X' % (a - k))
        if r: return r['abbr'] + ('+%d' % k if k else '')
    return '?'


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    ms = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    ch = Chip(img)
    pcs = collections.Counter(); c = ch.cpu
    for k in range(ms):
        ch.run(ICLK // 1000); pcs[c.pc & ~0xFF] += 1
        if c.unknown_ops or c.cb_errors: break
    print('pc %08X sr %08X vbr %08X r15 %08X icount %d unknown %d last_vec %d' % (c.pc, c.sr, c.vbr, c.r[15], c.icount, c.unknown_ops, c.last_vec))
    print('callback errors', c.cb_errors[:3])
    print('hot pages', [('%X' % p, n) for p, n in pcs.most_common(8)])
    print('interrupts', sorted(ch.taken.items()), 'CMT matches', ch.bus.cmt.matches, 'bank saves', c.bank_saves)
    R = regnames(); io = collections.Counter(); pcs_of = collections.defaultdict(set)
    for (pc, a, n, d), cnt in ch.bus.log.items(): io[(a, d)] += cnt; pcs_of[(a, d)].add(pc)
    for (a, d), cnt in sorted(io.items(), key=lambda x: -x[1])[:40]:
        print('  %s %08X %-10s %8d  pcs %s' % (d, a, name_of(R, a), cnt, ' '.join('%X' % p for p in sorted(pcs_of[(a, d)])[:4])))
    print('unmapped', [(d, '%X' % a, '%X' % pc, k) for (d, a, pc), k in ch.bus.unmapped.most_common(10)])
    print('FCU', ch.bus.fcu.log.most_common(12))
    print('unmodelled', ch.bus.adc.unmodelled.most_common(5), ch.bus.dmac.unmodelled.most_common(5))
    print('seen', ch.bus.board.seen.most_common(8))
