"""ATU-III crank / cam timing for the 2 MB Denso ECUs (SH72543R: 13A200, 3E10, 13T300).

From the SH7254R hardware manual (R01UH0480EJ0400), section 13:
- Timer A input captures (13.9-13.11): TIOR1A edge select per input TIA00-05 (01 rising, 10 falling,
  11 both), ICRA0-5 <- TCNTA on the edge, TSRA ICFA0-5 (bits 0-5; OVFA bit 7), TIERA the same bits,
  vectors ICIA0-5 152 153 156 157 160 161, OVIA 164. TCRA.EVOSEL1 (bits 5-3: 001 TIA00, 010 TIA01,
  100 TIA02) sends that input's extracted edges to timer B as its external event (AGCK).
  The noise cancellers are not modelled (the signals here are clean).
- Timer B (13.12-13.14): on each event with TIORB.EVCNTB: ICRB0 <- TCNTB0 (ICFB0), TCNTB0 <- 1,
  ICRB1 += TCNTB0, TCNTB1 + 1 (== OCRB1: CMFB1, ICRB2 <- ICRB1, ICRB1 <- 0), TCNTB6 <- 0,
  TCNTB4 <- TCNTB3 then TCNTB3 + PIM (TCNTB3 == 0: TCNTB4 <- 0, TCNTB5 runs to TCCLRB and restarts
  at 1). TCNTB0 / TCNTB2 count on the clock line TCRB.CKSELB; OCRB0 match: CMFB0. AGCK1 (the
  multiplied clock) gives PIM pulses per previous event interval: TCNTB6 counts them (OCRB6 match
  with TIORB.IOB6: CMFB6), TCNTB4 counts them up to TCNTB3 when TIORB.CCS, TCNTB5 follows TCNTB4
  up to TCCLRB: each step is one AGCKM pulse. TCNTB3-6, OCRB6/7 and TCCLRB keep the count in bits
  31-12. Vectors CMIB0 168, CMIB1 169, CMIB6 172, ICIB0 173. TSRB / TIERB: bit 0 B0 compare,
  1 B0 capture, 2 B1 compare, 3 B6 compare (TIERB bits 5-4 IREG: taken as 00).
- Counted as the code reads them, from the time: TCNTA, TCNTB0, TCNTB6, TCNTB4, TCNTB5.

Wheel: crank teeth and cam edges turning at a set speed, every edge at its own peripheral-clock
time; Chip.run stops the CPU at each edge, so a capture holds the counter at the edge and its
interrupt comes at once. Emulated: an idealised wheel, nothing read from a car.
"""
import collections
import json
import os

import periph

HERE = os.path.dirname(os.path.abspath(__file__))
ICIA = (152, 153, 156, 157, 160, 161)
OVIA = 164
CMIB0, CMIB1, CMIB6, ICIB0 = 168, 169, 172, 173


def vec_ipr():
    """vector -> (IPR number, shift) for the timer A / B vectors, from the manual's table"""
    V = json.load(open(os.path.join(HERE, 'docs', 'sh7254r_vectors.json')))
    out = {}
    for v in list(ICIA) + [OVIA, CMIB0, CMIB1, CMIB6, ICIB0] + [x for row in IMIC for x in row] + OVIC + ICIF:
        e = V.get(str(v))
        if e: out[v] = (e['ipr'], e['shift'])
    return out


class Wheel:
    """Crank and cam signals. Angles in crank degrees over the 720-degree cycle. Crank: `teeth`
    teeth per turn, the last `missing` left out, rising at a tooth's start and falling half a
    tooth later. Cams: the angles where each signal toggles (low before the first)."""
    def __init__(self, pclk_hz):
        self.pclk_hz = float(pclk_hz)
        self.rpm = 0.0; self.deg = 0.0; self.t = 0
        self.teeth = 60; self.missing = 2; self.cams = []
        self.edges_seen = collections.Counter()
        self._build()

    def _build(self):
        ev = []
        half = 180.0 / self.teeth
        for j in range(4 * self.teeth):                     # two turns, two edges per tooth
            if (j // 2) % self.teeth >= self.teeth - self.missing: continue
            ev.append((j * half, 0, j % 2 == 0))
        for s, angles in enumerate(self.cams):
            for e, a in enumerate(angles): ev.append((a % 720.0, 1 + s, e % 2 == 0))
        self.ev = sorted(ev)
        self.angles = [e[0] for e in self.ev]
        import bisect
        self.i = bisect.bisect_right(self.angles, self.deg) % max(1, len(self.ev))     # next edge to come

    def set(self, teeth=None, missing=None, cams=None):
        if teeth is not None: self.teeth = teeth
        if missing is not None: self.missing = missing
        if cams is not None: self.cams = [list(c) for c in cams]
        self._build()

    def dpp(self):
        return self.rpm * 6.0 / self.pclk_hz                # degrees per peripheral clock

    def _ahead(self):
        """degrees from self.deg to the next edge (self.i); edges at the same angle come one by one"""
        a = self.angles[self.i] - self.deg
        return a + 720.0 if a < -1e-6 else max(a, 0.0)

    def until(self, now):
        """peripheral clocks from `now` to the next edge, or None when the wheel stands"""
        d = self.dpp()
        if d <= 0 or not self.ev: return None
        return max(1, int(self._ahead() / d) + 1 - (now - int(self.t)))

    def advance(self, now, edge):
        """turn the wheel to peripheral time `now`, calling edge(sig, rising, t) at each edge"""
        d = self.dpp()
        if d <= 0 or not self.ev: self.t = now; return
        while True:
            te = self.t + self._ahead() / d
            if te > now: break
            i = self.i
            self.deg = self.angles[i]; self.t = te; self.i = (i + 1) % len(self.ev)
            sig, rising = self.ev[i][1], self.ev[i][2]
            self.edges_seen[sig] += 1
            edge(sig, rising, int(te))
        self.deg = (self.deg + (now - self.t) * d) % 720.0; self.t = now


class TimerA(periph.Model):
    """Timer A input captures (the counter TCNTA itself is in sh7254.ATU)."""
    lo, hi, name = 0xFFFFF204, 0xFFFFF240, 'ATU-A'

    def __init__(self, atu, timer_b):
        super().__init__()
        self.atu = atu; self.tb = timer_b
        self.tior1 = 0; self.tior2 = 0; self.tsr = 0; self.tier = 0; self.read1 = 0
        self.icr = [0] * 6; self.captures = [0] * 6
        r = self.regs
        r.add(0xFFFFF204, 2, lambda: self.tior1, lambda v: setattr(self, 'tior1', v & 0xFFF))
        r.add(0xFFFFF206, 2, lambda: self.tior2, lambda v: setattr(self, 'tior2', v & 0x3F3F))
        r.add(0xFFFFF208, 1, self._rsr, self._wsr)
        r.add(0xFFFFF209, 1, lambda: self.tier, lambda v: setattr(self, 'tier', v & 0xBF))
        r.add(0xFFFFF220, 4, atu._tcnta, atu._wtcnta)            # TCNTA stays sh7254.ATU's counter
        for n in range(6):
            r.add(0xFFFFF228 + 4 * n, 4, (lambda n=n: self.icr[n]))

    def _rsr(self):
        self.read1 |= self.tsr; return self.tsr

    def _wsr(self, v):
        clr = self.read1 & ~v & 0xBF; self.tsr &= ~clr; self.read1 &= ~clr

    def edge(self, n, rising, t):
        io = self.tior1 >> (2 * n) & 3
        if not ((rising and io & 1) or (not rising and io & 2)): return
        self.icr[n] = self.atu.tcnta_at(t); self.tsr |= 1 << n; self.captures[n] += 1
        sel = self.atu.tcra >> 3 & 7
        if (sel, n) in ((1, 0), (2, 1), (4, 2)): self.tb.event(t)

    def irqs(self):
        f = self.tsr & self.tier
        out = [ICIA[n] for n in range(6) if f >> n & 1]
        if f & 0x80: out.append(OVIA)
        return out


M20 = 0xFFFFF


class TimerB(periph.Model):
    lo, hi, name = 0xFFFFF300, 0xFFFFF360, 'ATU-B'

    def __init__(self, atu):
        super().__init__()
        self.atu = atu
        self.tcr = 0; self.tior = 0; self.tsr = 0; self.tier = 0; self.read1 = 0
        self.b0_base = 1; self.b0_t0 = 0; self.b0_cmp = False
        self.icrb0 = 0; self.ocrb0 = 0xFFFFFFFF; self.tcntb1 = 0; self.ocrb1 = 0xFF
        self.icrb1 = 0; self.icrb2 = 0; self.ldb = 0; self.rldb = 0; self.tcntb2 = 0; self.pim = 1
        self.ev_t = None; self.ev_int = 0                     # last event time, interval before it (pclk)
        self.b6_base = 0; self.b6_t0 = 0; self.ocrb6 = M20; self.ocrb7 = M20; self.b6_cmp = False
        self.b3 = 0; self.b4_base = 0; self.b4_t0 = 0; self.b5 = 1; self.cclr = 0
        self.agckm = 0                                        # AGCKM pulses so far (clock-bus line 5)
        self.events = 0
        r = self.regs
        r.add(0xFFFFF304, 1, lambda: self.tcr, lambda v: setattr(self, 'tcr', v & 3))
        r.add(0xFFFFF305, 1, lambda: self.tior, self._wtior)
        r.add(0xFFFFF306, 1, self._rsr, self._wsr)
        r.add(0xFFFFF307, 1, lambda: self.tier, lambda v: setattr(self, 'tier', v & 0x3F))
        r.add(0xFFFFF310, 4, lambda: self.tcntb0(self.now()), self._wb0)
        r.add(0xFFFFF314, 4, lambda: self.icrb0)
        r.add(0xFFFFF318, 4, lambda: self.ocrb0, lambda v: setattr(self, 'ocrb0', v))
        r.add(0xFFFFF31C, 1, lambda: self.tcntb1, lambda v: setattr(self, 'tcntb1', v & 0xFF))
        r.add(0xFFFFF31D, 1, lambda: self.ocrb1, lambda v: setattr(self, 'ocrb1', v & 0xFF))
        r.add(0xFFFFF320, 4, lambda: self.icrb1)
        r.add(0xFFFFF324, 4, lambda: self.icrb2)
        r.add(0xFFFFF330, 4, lambda: self.ldb, lambda v: setattr(self, 'ldb', v & 0xFFFFFF))
        r.add(0xFFFFF334, 4, lambda: self.rldb, lambda v: setattr(self, 'rldb', v & 0xFFFFFF00))
        r.add(0xFFFFF338, 2, lambda: self.pim, lambda v: setattr(self, 'pim', (v & 0xFFF) or 1))
        r.add(0xFFFFF33C, 4, lambda: self.tcntb2, lambda v: setattr(self, 'tcntb2', v & 0xFFFFFF00))
        r.add(0xFFFFF340, 4, lambda: self.b6(self.now()) << 12, self._wb6)
        r.add(0xFFFFF344, 4, lambda: self.ocrb6 << 12, lambda v: setattr(self, 'ocrb6', v >> 12))
        r.add(0xFFFFF348, 4, lambda: self.ocrb7 << 12, lambda v: setattr(self, 'ocrb7', v >> 12))
        r.add(0xFFFFF350, 4, lambda: self.b3 << 12, lambda v: setattr(self, 'b3', v >> 12 & M20))
        r.add(0xFFFFF354, 4, lambda: self.b4(self.now()) << 12, self._wb4)
        r.add(0xFFFFF358, 4, lambda: self.b5_at(self.now()) << 12, self._wb5)
        r.add(0xFFFFF35C, 4, lambda: self.cclr << 12, lambda v: setattr(self, 'cclr', v >> 12 & M20))

    def now(self): return self.atu.now()

    def on(self): return self.atu.enr >> 2 & 1 and self.atu.enr >> 1 & 1

    def div(self): return self.atu.pscr[self.tcr & 3] + 1

    def _wtior(self, v):
        t = self.now(); self._settle(t); self.tior = v & 0xF9

    def _rsr(self):
        self.read1 |= self.tsr; return self.tsr

    def _wsr(self, v):
        clr = self.read1 & ~v & 0xF; self.tsr &= ~clr; self.read1 &= ~clr

    # -- counters worked out from the time
    def tcntb0(self, t):
        if not self.on(): return self.b0_base
        return (self.b0_base + (t - self.b0_t0) // self.div()) & 0xFFFFFFFF

    def _wb0(self, v):
        self.b0_base = v; self.b0_t0 = self.now(); self.b0_cmp = False

    def agck1(self, t):
        """AGCK1 pulses since the last event (PIM per previous interval)"""
        if not self.on() or self.ev_t is None or not self.ev_int: return 0
        return int((t - self.ev_t) * self.pim // self.ev_int)

    def b6(self, t):
        return (self.b6_base + self.agck1(t) - self.agck1(self.b6_t0)) & M20 if self.b6_t0 >= (self.ev_t or 0) else self.b6_base

    def _wb6(self, v):
        self.b6_base = v >> 12 & M20; self.b6_t0 = self.now()

    def b4(self, t):
        v = self.b4_base + self.agck1(t) - self.agck1(self.b4_t0)
        if self.tior & 8 and self.b4_base <= self.b3: v = min(v, self.b3)
        return v & M20

    def _wb4(self, v):
        self.b4_base = v >> 12 & M20; self.b4_t0 = self.now()

    def b5_at(self, t):
        if self.tior & 0x40: return self.b5
        return max(self.b5, min(self.b4(t), self.cclr)) if self.cclr else self.b5

    def _wb5(self, v):
        self._settle(self.now()); self.b5 = v >> 12 & M20

    def agckm_at(self, t):
        """AGCKM pulses (clock-bus line 5) up to time t"""
        return self.agckm + max(0, self.b5_at(t) - self.b5)

    def _settle(self, t):
        """bring TCNTB5 (and the AGCKM count) up to time t"""
        n = self.b5_at(t)
        if n > self.b5: self.agckm += n - self.b5; self.b5 = n

    # -- the external event (AGCK)
    def event(self, t):
        if not self.on() or not self.tior & 0x20: return
        self.events += 1
        self._settle(t)
        v = self.tcntb0(t)
        self.icrb0 = v; self.tsr |= 2; self.b0_base = 1; self.b0_t0 = t; self.b0_cmp = False
        self.icrb1 = (self.icrb1 + v) & 0xFFFFFFFF
        self.tcntb1 = (self.tcntb1 + 1) & 0xFF
        if self.tcntb1 == self.ocrb1:
            self.tsr |= 4; self.icrb2 = self.icrb1; self.icrb1 = 0
        if not self.tior & 0x10:                              # LDEN = 0: TCNTB2 / RLDB loaded
            src = self.ldb if self.tior & 0x80 else self.icrb0 & 0xFFFFFF
            self.tcntb2 = (src << 8) & 0xFFFFFFFF; self.rldb = ((src - self.pim) << 8) & 0xFFFFFF00
        if self.ev_t is not None: self.ev_int = t - self.ev_t
        self.ev_t = t
        self.b6_base = 0; self.b6_t0 = t; self.b6_cmp = False
        if self.b3 == 0:
            if self.cclr and not self.tior & 0x40 and self.b5 < self.cclr: self.agckm += self.cclr - self.b5
            self.b4_base = 0; self.b5 = 1
        else:
            self.b4_base = self.b3
        self.b4_t0 = t
        self.b3 = (self.b3 + self.pim) & M20

    def tick(self, pclk):
        t = self.now()
        self._settle(t)
        if not self.b0_cmp and self.on() and self.tcntb0(t) >= self.ocrb0:
            self.tsr |= 1; self.b0_cmp = True
        if not self.b6_cmp and self.tior & 1 and self.b6(t) >= self.ocrb6 and self.ev_t is not None:
            self.tsr |= 8; self.b6_cmp = True

    def irqs(self):
        out = []
        f = self.tsr & self.tier
        if f & 1: out.append(CMIB0)
        if f & 2: out.append(ICIB0)
        if f & 4: out.append(CMIB1)
        if f & 8: out.append(CMIB6)
        return out


class Engine:
    """The wheel on the timer inputs. route: signal (0 crank, 1.. cams) -> timer A input number."""
    def __init__(self, bus):
        self.bus = bus; self.wheel = Wheel(bus.pclk_hz)
        self.route = {0: 0, 1: 1, 2: 2}

    def until(self, now):
        return self.wheel.until(now)

    def advance(self, now):
        self.wheel.advance(now, self._edge)

    def _edge(self, sig, rising, t):
        n = self.route.get(sig)
        if n is not None: self.bus.atua.edge(n, rising, t)

    def rpm(self, r):
        self.advance(self.bus.atu.now()); self.wheel.rpm = float(r)


M24 = 0xFFFFFF
IMIC = [[176 + 8 * n + m for m in range(4)] for n in range(5)]
OVIC = [180 + 8 * n for n in range(5)]


def ticks(atu, tb, line, t0, t1):
    """counts of clock-bus line `line` between peripheral times t0 and t1 (lines 0-3: the
    prescalers; 5: AGCKM from timer B; 4 (TCLKA): none)"""
    if t1 <= t0: return 0
    if line < 4:
        if not atu.enr >> 1 & 1: return 0
        d = atu.pscr[line] + 1
        return t1 // d - t0 // d
    if line == 5: return tb.agckm_at(t1) - tb.agckm_at(t0)
    return 0


class TimerC(periph.Model):
    """ATU-III timer C: 5 subblocks at 0xFFFFF440 + 0x20 n (TCRC +0: FCMC 7-4, PWM 3, clock line 2-0;
    TIERC +1, TIORC +2, TSRC +4: IMFC0-3 bits 0-3, OVFC bit 4; GRCn0-3 +8, +0xC, +0x10, +0x14;
    TCNTC +0x18, 24 bits), TSTRC 0xFFFFF400. Modelled: counting (on the clock-bus line, line 5 =
    AGCKM, the crank-angle clock), compare match (IOC 001-011) setting IMFC, PWM clearing on GRCn0,
    overflow, interrupts IMICnm (176 + 8n + m) and OVICn (180 + 8n). Input capture (IOC 101-111)
    on edges a plant model gives through edge() (afsensor.py: the front O2 heater's drive line on
    TIOC21). Output pin levels: not modelled."""
    lo, hi, name = 0xFFFFF400, 0xFFFFF4E0, 'ATU-C'

    def __init__(self, atu, tb):
        super().__init__()
        self.atu = atu; self.tb = tb; self.tstr = 0
        self.tcr = [0] * 5; self.tier = [0] * 5; self.tior = [0] * 5; self.tsr = [0] * 5; self.read1 = [0] * 5
        self.gr = [[0] * 4 for _ in range(5)]
        self.base = [0] * 5; self.t0 = [0] * 5; self.seen = [0] * 5
        self.matches = collections.Counter(); self.captures = collections.Counter()
        r = self.regs
        r.add(0xFFFFF400, 1, lambda: self.tstr, self._wtstr)
        for n in range(5):
            b = 0xFFFFF440 + 0x20 * n
            r.add(b, 1, (lambda n=n: self.tcr[n]), (lambda v, n=n: self._wtcr(n, v)))
            r.add(b + 1, 1, (lambda n=n: self.tier[n]), (lambda v, n=n: self.tier.__setitem__(n, v & 0x1F)))
            r.add(b + 2, 2, (lambda n=n: self.tior[n]), (lambda v, n=n: self.tior.__setitem__(n, v & 0x7777)))
            r.add(b + 4, 1, (lambda n=n: self._rsr(n)), (lambda v, n=n: self._wsr(n, v)))
            for m in range(4):
                r.add(b + 8 + 4 * m, 4, (lambda n=n, m=m: self.gr[n][m]), (lambda v, n=n, m=m: self.gr[n].__setitem__(m, v & M24)))
            r.add(b + 0x18, 4, (lambda n=n: self.cnt(n, self.atu.now())), (lambda v, n=n: self._wcnt(n, v)))

    def running(self, n): return self.tstr >> n & 1 and self.atu.enr >> 3 & 1

    def cnt(self, n, t):
        if not self.running(n): return self.base[n]
        return (self.base[n] + ticks(self.atu, self.tb, self.tcr[n] & 7, self.t0[n], t)) & M24

    def _freeze(self, n):
        t = self.atu.now(); self.check(n, t); self.base[n] = self.cnt(n, t); self.t0[n] = t; self.seen[n] = self.base[n]

    def _wtstr(self, v):
        for n in range(5): self._freeze(n)
        self.tstr = v & 0x1F

    def _wtcr(self, n, v):
        self._freeze(n); self.tcr[n] = v

    def _wcnt(self, n, v):
        self.base[n] = v & M24; self.t0[n] = self.atu.now(); self.seen[n] = self.base[n]

    def _rsr(self, n):
        self.read1[n] |= self.tsr[n]; return self.tsr[n]

    def _wsr(self, n, v):
        clr = self.read1[n] & ~v & 0x1F; self.tsr[n] &= ~clr; self.read1[n] &= ~clr
        self.tcr[n] &= ~((clr & 0xF) << 4)                    # FCMC cleared with its flag

    def check(self, n, t):
        """compare matches between the last check and time t"""
        if not self.running(n): return
        old = self.seen[n]; new = self.cnt(n, t)
        if new == old: return
        inc = (new - old) & M24
        for m in range(4):
            io = self.tior[n] >> (4 * m) & 7
            if not 1 <= io <= 3: continue
            if (self.gr[n][m] - old - 1) & M24 < inc:
                self.tsr[n] |= 1 << m; self.matches[(n, m)] += 1
                if m == 0 and self.tcr[n] & 8:             # PWM: cleared on GRCn0
                    rest = (new - self.gr[n][0]) & M24
                    self.base[n] = rest; self.t0[n] = t; new = rest
        if old + inc > M24: self.tsr[n] |= 0x10
        self.seen[n] = new

    def edge(self, n, m, rising, t=None):
        """an edge on pin TIOCnm (from a plant model): with GRCnm set to input capture on that edge
        (IOCnm 101 rising, 110 falling, 111 both) the counter is captured into GRCnm and IMFCnm set.
        Capture works with the counter stopped too (it then captures the stopped value)."""
        io = self.tior[n] >> (4 * m) & 7
        if io < 5 or (io == 5 and not rising) or (io == 6 and rising): return False
        t = self.atu.now() if t is None else t
        self.check(n, t)
        self.gr[n][m] = self.cnt(n, t); self.tsr[n] |= 1 << m; self.captures[(n, m)] += 1
        return True

    def until(self, n, now):
        """peripheral clocks to subblock n's next time-driven compare match, or None"""
        if not self.running(n) or (self.tcr[n] & 7) > 3: return None
        c = self.cnt(n, now); d = self.atu.pscr[self.tcr[n] & 7] + 1; best = None
        for m in range(4):
            if 1 <= self.tior[n] >> (4 * m) & 7 <= 3:
                left = ((self.gr[n][m] - c) & M24) or 0x1000000
                best = left if best is None else min(best, left)
        return None if best is None else best * d

    def tick(self, pclk):
        t = self.atu.now()
        for n in range(5): self.check(n, t)

    def irqs(self):
        out = []
        for n in range(5):
            f = self.tsr[n] & self.tier[n]
            if not f: continue
            out += [IMIC[n][m] for m in range(4) if f >> m & 1]
            if f & 0x10: out.append(OVIC[n])
        return out


class TimerD(periph.Model):
    """ATU-III timer D, the counters only: TCNT1Dn / TCNT2Dn (0xFFFFF520 + 0x10 n, + 4) on the
    clock-bus lines TCRDn (+0xC) selects (bits 6-4 / 10-8; line 5 = AGCKM, the angle clock),
    started by TSTRD (0xFFFFF500) bit n. Compare matches, one-shot pulses and down counters (the
    injection / ignition outputs) are not modelled: those registers keep what is written."""
    lo, hi, name = 0xFFFFF500, 0xFFFFF560, 'ATU-D'

    def __init__(self, atu, tb):
        super().__init__()
        self.atu = atu; self.tb = tb; self.tstr = 0; self.tcr = [0] * 4
        self.base = [[0, 0] for _ in range(4)]; self.t0 = [[0, 0] for _ in range(4)]
        r = self.regs
        r.add(0xFFFFF500, 1, lambda: self.tstr, self._wtstr)
        for n in range(4):
            b = 0xFFFFF520 + 0x10 * n
            for k in range(2):
                r.add(b + 4 * k, 4, (lambda n=n, k=k: self.cnt(n, k, self.atu.now())), (lambda v, n=n, k=k: self._wcnt(n, k, v)))
            r.add(b + 0xC, 2, (lambda n=n: self.tcr[n]), (lambda v, n=n: self._wtcr(n, v)))

    def running(self, n): return self.tstr >> n & 1 and self.atu.enr >> 4 & 1

    def line(self, n, k): return self.tcr[n] >> (4 if k == 0 else 8) & 7

    def cnt(self, n, k, t):
        if not self.running(n): return self.base[n][k]
        return (self.base[n][k] + ticks(self.atu, self.tb, self.line(n, k), self.t0[n][k], t)) & 0xFFFFFFFF

    def _freeze(self):
        t = self.atu.now()
        for n in range(4):
            for k in range(2): self.base[n][k] = self.cnt(n, k, t); self.t0[n][k] = t

    def _wtstr(self, v): self._freeze(); self.tstr = v & 0xF

    def _wtcr(self, n, v): self._freeze(); self.tcr[n] = v & 0x7777

    def _wcnt(self, n, k, v): self.base[n][k] = v; self.t0[n][k] = self.atu.now()


ICIF = [312 + n for n in range(20)]          # ICIF0-19 (ICIF9 321, ICIF13 325 on the 2 MB builds)


class TimerF(periph.Model):
    """ATU-III timer F, as the 2 MB programs use it (13A200 / 3E10 / 13T300 code at 0x2F046-0x2F33C,
    0x255BE, handlers 0x27D92 / 0x27DCC): 20 channels at 0xFFFFFA80 + 0x20 n, started by TSTRF
    (0xFFFFFA04) bit n. TCRF +0 (bits 4-2 mode, 1-0 clock line), TIERF +1 bit 0, TSRF +3 bit 0 the
    capture flag (bits 1 and 3, the overflows, stay 0). In the mode the programs set (TCRF bits 4-2 =
    100) a rising edge of the input latches the high time of the period that just ended in +0x10 and
    the period since the previous rising edge in +0x18 (the program takes +0x18 - +0x10 as the low time), both in counts of the clock line, and sets TSRF bit 0
    (interrupt ICIFn when TIERF bit 0). Other registers keep what is written. Noise cancellers
    (0xFFFFFA10 + 2 n) are not modelled.

    Inputs: pwm[n] = (frequency Hz, duty 0..1), set by a plant model. On the 2 MB builds channel 9 is
    the accelerator pedal (a PWM signal: the program takes high / (high + low)) and channel 13 a
    second pulse input. Emulated signals, nothing read from a car."""
    lo, hi, name = 0xFFFFFA00, 0xFFFFFD00, 'ATU-F'

    def __init__(self, atu, tb):
        super().__init__()
        self.atu = atu; self.tb = tb; self.tstr = 0
        self.tcr = [0] * 20; self.tier = [0] * 20; self.tsr = [0] * 20
        self.period = [0] * 20; self.high = [0] * 20; self.store = {}
        self.pwm = {}; self.next = {}; self.captures = [0] * 20
        r = self.regs
        r.add(0xFFFFFA04, 4, lambda: self.tstr, lambda v: setattr(self, 'tstr', v & 0xFFFFF))
        for n in range(20):
            b = 0xFFFFFA80 + 0x20 * n
            r.add(b, 1, (lambda n=n: self.tcr[n]), (lambda v, n=n: self.tcr.__setitem__(n, v & 0xFF)))
            r.add(b + 1, 1, (lambda n=n: self.tier[n]), (lambda v, n=n: self.tier.__setitem__(n, v & 0xFF)))
            r.add(b + 3, 1, (lambda n=n: self.tsr[n]), (lambda v, n=n: self.tsr.__setitem__(n, self.tsr[n] & v)))
            r.add(b + 0x10, 4, (lambda n=n: self.high[n]), (lambda v, n=n: self.high.__setitem__(n, v)))
            r.add(b + 0x18, 4, (lambda n=n: self.period[n]), (lambda v, n=n: self.period.__setitem__(n, v)))

    # counts per second: the programs turn the captured counts into milliseconds with x 9.765625e-7
    # (0x2C084), so the counts are taken at 1.024e9 per second. The TCRF clock-line bits and the
    # ATU prescalers are not used for this; it keeps the programs' conversion exact.
    COUNTS_PER_S = 1.024e9

    def rate(self, n):
        """counts per peripheral clock"""
        return self.COUNTS_PER_S / self.atu.bus.pclk_hz

    def tick(self, pclk):
        now = self.atu.now()
        for n, (hz, duty) in list(self.pwm.items()):
            if hz <= 0: self.next.pop(n, None); continue
            per = self.atu.bus.pclk_hz / hz if hasattr(self.atu, 'bus') else 40e6 / hz
            t = self.next.get(n)
            if t is None: self.next[n] = now + per; continue
            while t <= now:
                if self.tstr >> n & 1 and (self.tcr[n] >> 2 & 7) == 4:
                    k = self.rate(n)
                    self.period[n] = int(per * k) & 0xFFFFFFFF
                    self.high[n] = int(per * max(0.0, min(1.0, duty)) * k) & 0xFFFFFFFF
                    self.tsr[n] |= 1; self.captures[n] += 1
                t += per
            self.next[n] = t

    def irqs(self):
        return [ICIF[n] for n in range(20) if self.tsr[n] & 1 and self.tier[n] & 1]
