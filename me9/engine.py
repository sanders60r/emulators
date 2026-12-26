"""
Engine-side signals for the ME9 emulator: a 60-2 crank wheel and two cam wheels seen through
the ECU's TPU3 functions, modelled at the level of what the application reads (high-level TPU
function model; the TPU microcode is custom and not emulated).

What the application uses (P010E500; found from its code):
  - crank decoder: TPU A ch0 (function 0xE) with status on ch15 (function 0xF); TPU B ch0/ch15
    mirror it. Channel descriptors at 0xF1C28 (0x24 bytes each).
  - ch0  w0:w1  last tooth period, 24 bits, TCR1 ticks (TCR1 = 56 MHz / 6 = 9.333 MHz; the
                application converts with 0x7FBB84 = 35109: ticks * 35109 >> 15 = 0.1 us)
         w0 hi  revolution (0/1 of the 720 degree cycle), w5 lo position 0..59, w6 lo 0..119
  - ch15 unsynchronised: w2 hi activity counter (engine-stop check 0x128744), w2lo:w3 previous
                tooth period (gap check 0x25ED0), w4 = 0x8000 | stage << 8
         synchronised: w4 bit 15 clear; events are added to the counter in w6 hi and decoded by
                size in the interrupt handler 0x2B7C0: +0x78 segment (144 degrees, 5 per cycle,
                time in w2:w3), +0x32 cam edge (time in w4:w5). nmot_w comes from the segment
                time (0x7FB730): 800 rpm -> nmot_w 3198 (799.5 rpm, integer truncation).
  - angle channels TPU A ch9 (intake cam) and ch10 (exhaust cam), function C: edge captures
    with the crank angle (see cam_capture). Their interrupts drive the angle scheduler that
    starts the combustion-synchronous calculations (load, ignition, injection).
  - TPU B ch9 (function 7): cam level interrupt, handler 0x2F7F4 -> 0x1221DC.
  - interrupts: CISR bits on each TPU's IMB level (TICR), dispatched by 0x2BAF8.
  - host service requests are completed at once (me9hw.Tpu); function C requests also raise
    the channel interrupt, which steps the channel's state machine (0x2D2CC) to running.
"""
import me9hw

B = 0x400000
TCR1_DIV = 6                          # CPU clocks per TCR1 tick
TEETH = 60; MISSING = 2


class CrankModel:
    def __init__(self, cpu, regs, hw, rpm=0.0):
        self.cpu, self.regs, self.hw = cpu, regs, hw
        self.tpus = [B + 0x304000, B + 0x304400]
        self.rpm = 0.0
        self.pos = 0                  # next tooth position, 0..119 (720 degrees)
        self.last_edge = None         # icount of the last real tooth edge
        self.prev_period = 0
        self.real_teeth = 0
        self.gaps = 0
        self.counter = 0
        self.ev_counter = 0
        self.synced = False
        self.stage = 0
        self.cisr = {t: 0 for t in self.tpus}
        for t in self.tpus:
            regs.whook[t + 0x20] = self.cisr_write(t)
            regs.rhook[t + 0x20] = self.cisr_read(t)
            regs.rhook[t + 0x21] = self.cisr_read(t)
        self.events = 0
        self.overrides = []           # (address, size, value) held at every event (see Overrides)
        self.ticks = []               # fn() called every 1 ms (toucan.CanBus.step ...)
        self.hsr_log = []
        self.angle_ch = set()
        self._cam = {}
        for tp in hw.tpus: tp.on_hsr = self.hsr
        self.next_tooth = None
        self.cam_seen = False
        self.cams = None              # CamPhasers: cam angle offsets (deg crank) for ch9 / ch10
        self.normal_period = 0        # TCR1 ticks of the last tooth that was not across the gap
        self.last_T = None            # TCR1 time and position of the last real tooth
        self.last_pos = 0
        self.next_tick = cpu.icount + self.TICK
        cpu.on_event = self.on_event
        self.set_rpm(rpm)
        self.schedule()

    # -- TPU register images -------------------------------------------------------------
    def cisr_read(self, t):
        def rd(a, n):
            v = self.cisr[t]
            if n == 2: return v
            return (v >> 8) & 0xFF if a == t + 0x20 else v & 0xFF
        return rd

    def cisr_write(self, t):
        def wr(a, n, v):
            if n == 1: v = (v << 8 | 0xFF) if a == t + 0x20 else (0xFF00 | v)
            self.cisr[t] &= v & 0xFFFF     # write 0 to clear, 1 = no change
            self.update_irq()
        return wr

    def tpu_level(self, t):
        ticr = self.regs._raw(t + 0x08, 2)
        return ((ticr >> 6) & 3) * 8 + ((ticr >> 8) & 7)

    def update_irq(self):
        imb = 0
        for t in self.tpus:
            if self.cisr[t] & self.regs._raw(t + 0x0A, 2):
                imb |= 1 << self.tpu_level(t)
        self.set_imb(imb)

    _imb_mine = 0
    def set_imb(self, bits):
        cpu = self.cpu
        if hasattr(cpu, 'imb') and not isinstance(cpu.imb, type(None)) and type(cpu).__name__ == 'CPPC':
            cpu.imb = (cpu.imb & ~self._imb_mine) | bits
        else:
            ic = self.hw.intc; ic.imb = (ic.imb & ~self._imb_mine) | bits
        self._imb_mine = bits

    def w(self, t, ch, k, v, mask=0xFFFF):
        a = t + 0x100 + ch * 0x10 + 2 * k
        self.regs._store(a, 2, (self.regs._raw(a, 2) & ~mask) | (v & mask))

    def r(self, t, ch, k):
        return self.regs._raw(t + 0x100 + ch * 0x10 + 2 * k, 2)

    def hsr(self, t, ch, fn, hs):
        if len(self.hsr_log) < 2000:
            self.hsr_log.append((self.cpu.icount, t, ch, fn, hs))
        if fn == 0xC:
            # angle-event channel: completes the request with an interrupt and reports the
            # current tooth position in w4 hi (read by 0x2CD88)
            self.angle_ch.add((t, ch))
            self.w(t, ch, 4, (self.pos % 120) << 8, 0xFF00)
            self.cisr[t] |= 1 << ch
            self.update_irq()

    # -- crank ----------------------------------------------------------------------------
    TICK = int(me9hw.CPU_HZ / 1000)       # 1 ms housekeeping event (overrides)

    def set_rpm(self, rpm):
        self.rpm = float(rpm)
        if self.rpm > 0 and self.next_tooth is None:
            self.next_tooth = self.cpu.icount + self.tooth_clocks()
        if self.rpm <= 0:
            self.next_tooth = None
            self.cam_seen = False     # stopped: the phase has to be found again
        self.schedule()

    def tooth_clocks(self):
        return max(32, int(me9hw.CPU_HZ * 60.0 / (self.rpm * TEETH)))

    def schedule(self):
        t = self.next_tick if self.next_tooth is None else min(self.next_tick, self.next_tooth)
        self.cpu.event_at = t

    def on_event(self):
        now = self.cpu.icount
        if self.next_tooth is not None and now >= self.next_tooth:
            self.tooth()
            self.next_tooth += self.tooth_clocks()
            if self.next_tooth <= now: self.next_tooth = now + 32
        if now >= self.next_tick:
            self.next_tick = now + self.TICK
            for a, n, v in self.overrides:
                self.hw_write(a, n, v)
            for f in self.ticks: f()
        self.schedule()

    def hw_write(self, a, n, v):
        b = self.hw.bus
        (b.wr8 if n == 1 else b.wr16 if n == 2 else b.wr32)(a, v)

    def cam_ok(self):
        """Phase from the cam: the decoder knows which of the two crank revolutions it is in only
        once the cam signal (TPU B ch9 level edge) has been seen after the crank gap. Until then
        it stays unsynchronised (stage 4: gap found, phase unknown), as the real one does."""
        return self.cam_seen

    # cam wheels on TPU A ch9 (intake) and ch10 (exhaust), function C: each edge is captured
    # with its TCR1 time (w0:w1, bit 31 = level), the time and period of the last crank tooth
    # (w2:w3, w4:w5 low 24 bits) and that tooth's position (w4 hi, 0..119). The application
    # (0x2CB64) uses the level-0 edges: angle = pos*60 + (t_edge - t_tooth)*60/period.
    # Its plausibility check (0x1171F8) expects 4 such edges per 720 degrees.
    # Cam wheel (from the application's pattern table, pointer 0x7FBD88: 8 edges per 720
    # degrees, gaps 6 6 24 6 24 24 6 24 tooth positions; matched by 0x2F874, the result
    # checked against the crank position by 0x19D204, error 0xA -> restart after 1 miss).
    # Base position 15 = state byte +0x63 of each cam channel. Edges alternate high/low.
    CAM_GAPS = (6, 6, 24, 6, 24, 24, 6, 24)
    CAM_BASE = {9: 15, 10: 15}

    @classmethod
    def cam_edges(cls, ch):
        out, p, lvl = {}, cls.CAM_BASE[ch], 1
        for g in cls.CAM_GAPS:
            out[p % 120] = lvl; p += g; lvl ^= 1
        return out

    def cam_capture(self, t, ch, level, t_edge, t_tooth, period, pos):
        self.w(t, ch, 0, (level << 15) | (t_edge >> 16) & 0x3FFF)
        self.w(t, ch, 1, t_edge & 0xFFFF)
        self.w(t, ch, 2, (t_tooth >> 16) & 0x3FFF)
        self.w(t, ch, 3, t_tooth & 0xFFFF)
        self.w(t, ch, 4, pos << 8 | (period >> 16) & 0xFF)
        self.w(t, ch, 5, period & 0xFFFF)
        self.cisr[t] |= 1 << ch

    CAM_CH = 9            # TPU B channel 9 (function 7): cam edge interrupt, level in w4 bit 15

    def cam_edge(self, level):
        t = self.tpus[1]
        self.w(t, self.CAM_CH, 4, 0x8000 if level else 0, 0x8000)
        self.cisr[t] |= 1 << self.CAM_CH

    CAM_POS = 30          # cam edge at this tooth position (of 0..119 = 720 degrees)

    def cam_teeth(self, ch):
        return int(round(self.cams.offset(ch) / 6.0)) if self.cams is not None else 0
    SEG0 = 20             # first segment (144 degree, one per cylinder) event position: cfg byte
    SEG = 24              # 0x7F83B0+0xB and object +0x78 hold 0x14; 120 / 5 cylinders = 24

    def tcr1(self):
        return (self.cpu.icount // TCR1_DIV) & 0x3FFFFFFF

    def tooth(self):
        """One tooth position. Unsynchronised, the decoder reports its stage on ch15 w4 (bit 15
        set, stage in bits 14:8), a changing activity byte in ch15 w2 hi and the previous tooth
        period in ch15 w2:w3. Synchronised (ch15 w4 bit 15 clear) it reports events by adding to
        the counter in ch15 w6 hi, which the interrupt handler 0x2B7C0 decodes by size:
          +0x78  segment (every 144 degrees: 5 per 720), time in ch15 w2:w3 (30-bit TCR1)
                 -> 0x2B6A8, whose difference is the segment time obj+0x24 that nmot_w uses
          +0x32  cam edge, time in ch15 w4:w5 (30-bit TCR1)               -> 0x2B568
          (+7 and +1 are error reports: unused here)"""
        pos = self.pos
        self.pos = (pos + 1) % (2 * TEETH)
        cp = (self.CAM_POS + self.cam_teeth(9)) % (2 * TEETH)
        cam = pos == cp
        if pos in (cp, (cp + TEETH) % (2 * TEETH)):
            self.cam_edge(pos == cp)
            if self.gaps >= 1: self.cam_seen = True
        if pos % TEETH >= TEETH - MISSING:
            return                                    # missing tooth: no edge
        now = self.cpu.icount
        period = (now - self.last_edge) // TCR1_DIV if self.last_edge is not None else 0xFFFFFF
        period = min(period, 0xFFFFFF)
        self.last_edge = now
        self.real_teeth += 1
        gap = pos % TEETH == 0 and self.real_teeth > 1
        if gap:
            self.gaps += 1
        seg = (pos - self.SEG0) % self.SEG == 0
        stage = 1 if self.real_teeth < 3 else 2
        if self.gaps >= 1: stage = 3
        if self.gaps >= 2: stage = 4
        was = self.synced
        self.synced = self.gaps >= 3 and self.cam_ok()
        self.counter = (self.counter + 1) & 0xFF
        T = self.tcr1()
        ev = 0
        if self.synced and was:
            if seg: ev += 0x78
            if cam: ev += 0x32
        self.ev_counter = (self.ev_counter + ev) & 0xFF
        for t in self.tpus:
            self.w(t, 0, 0, (pos // TEETH) << 8 | period >> 16)
            self.w(t, 0, 1, period & 0xFFFF)
            self.w(t, 0, 5, pos % TEETH, 0x00FF)
            self.w(t, 0, 6, pos, 0x00FF)
            if not self.synced:
                self.w(t, 15, 2, self.counter << 8 | self.prev_period >> 16)
                self.w(t, 15, 3, self.prev_period & 0xFFFF)
                self.w(t, 15, 4, 0x8000 | stage << 8, 0xFF00)
            else:
                if seg or not was:
                    self.w(t, 15, 2, T >> 16); self.w(t, 15, 3, T & 0xFFFF)
                if cam and was:
                    self.w(t, 15, 4, (T >> 16) & 0x3FFF); self.w(t, 15, 5, T & 0xFFFF)
                elif not was:
                    self.w(t, 15, 4, 0)
                self.w(t, 15, 6, self.ev_counter << 8, 0xFF00)
            self.cisr[t] |= 1
        if not gap and 0 < period < 0xFFFFFF: self.normal_period = period
        if self.cams is None:
            for t, ch in self.angle_ch:
                edges = self._cam.setdefault(ch, self.cam_edges(ch))
                if pos in edges:
                    self.cam_capture(t, ch, edges[pos], T, T, period, pos)
        elif self.last_T is not None and self.normal_period:
            # edges at crank angle (base tooth * 6 + phaser offset), reported at the first real
            # tooth after them with the last real tooth's time and position and the time of the
            # edge itself, as the TPU captures them (angle = pos*6 + (t_edge - t_tooth)*6/period)
            lo, hi = self.last_pos * 6.0, pos * 6.0
            if hi <= lo: hi += 720.0
            for t, ch in self.angle_ch:
                off = self.cams.offset(ch)
                for p, lvl in self.cam_edges(ch).items():
                    d = (p * 6.0 + off) % 720.0
                    if d <= lo: d += 720.0
                    if lo < d <= hi:
                        frac = (d - lo) / 6.0
                        te = (self.last_T + int(frac * self.normal_period)) & 0x3FFFFFFF
                        self.cam_capture(t, ch, lvl, te, self.last_T, self.normal_period, self.last_pos)
        self.last_T, self.last_pos = T, pos
        self.prev_period = period
        self.stage = stage
        self.events += 1
        self.update_irq()


class Qadc:
    """QADC64 A (0x704800) and B (0x704C00) as the application uses them.

    The application reads conversions through a logical channel table it builds in RAM at
    0x805890 (8 bytes per entry: result register address, ready-mask bit), read by 0x28094(id):
      ids 0x00-0x0F -> QADC A queue 2 results 0x30-0x3F (right-justified, 0x704AE0 + 2*id)
      ids 0x10-0x1F -> QADC B queue 2 results 0x30-0x3F (0x704EE0 + 2*(id-0x10))
    A result is used only when its queue has completed (QASR0 CF/PF flags, sampled by 0x28014
    into the ready mask 0x7FA0BC). Continuous scanning is modelled: QASR0 always shows queue 1
    and 2 complete, and the result registers hold the set voltages (10 bits, 5 V reference).
    """
    QASR0 = 0x10
    VREF = 5.0

    def __init__(self, regs, volts=None):
        self.regs = regs
        self.bases = [B + 0x304800, B + 0x304C00]
        self.volts = {}
        for i, base in enumerate(self.bases):
            regs.rhook[base + self.QASR0] = self.qasr_read(base)
            regs.whook[base + self.QASR0] = self.qasr_write(base)
            for r in range(64):
                for a in (0x280, 0x300, 0x380):
                    regs.rhook[base + a + 2 * r] = self.result_read(i, r, a)
        if volts: self.volts.update(volts)

    def set(self, **volts_by_id):
        self.volts.update(volts_by_id)

    PORTQA, DDRQA, CCW = 0x06, 0x08, 0x200

    def counts(self, i, r):
        lid = (r - 0x30) + 16 * i if r >= 0x30 else None
        v = self.volts.get(lid, 0.0) if lid is not None else self.volts.get(('q1', i, r), 0.0)
        # Port QA pins (AN52-AN59) switched to outputs convert the level the ECU drives. The ECU
        # uses this as a pin self-test: PS50F100 0x23708 drives PQA7 low on QADC B (0x31808, id
        # 0x1F) and wants the conversion under 21 / 512 (limit and count in calibration; the P1
        # programs carry count 0xFF, so the test never latches there). Without it the Focus sets
        # its throttle shut-off reason r13-0x7EDC.
        base = self.bases[i]
        ch = self.regs._raw(base + self.CCW + 2 * r, 2) & 0x3F
        if 52 <= ch <= 59:
            bit = 1 << (ch - 52 + 8)
            if self.regs._raw(base + self.DDRQA, 2) & bit:
                v = self.VREF if self.regs._raw(base + self.PORTQA, 2) & bit else 0.0
        return max(0, min(1023, int(round(v / self.VREF * 1023))))

    def result_read(self, i, r, kind):
        def rd(a, n):
            c = self.counts(i, r)
            if kind == 0x280: return c
            if kind == 0x380: return c << 6
            return ((c - 512) << 6) & 0xFFFF
        return rd

    def qasr_read(self, base):
        def rd(a, n):
            v = (self.regs._raw(base + self.QASR0, 2) & 0x0FFF) | 0xF000   # CF1 PF1 CF2 PF2
            return v if n == 2 else v >> 8
        return rd

    def qasr_write(self, base):
        def wr(a, n, v):
            self.regs._store(base + self.QASR0, 2, (v & 0x0FFF) if n == 2 else (v << 8) & 0x0F00)
        return wr


class Mios:
    """MIOS14 counters and the PWM pedal input, as the application uses them.

    The accelerator pedal is a PWM sensor ('APU PWM signal'), measured by MDASM 27 in input
    pulse-width mode (SCR 0x0821) on the counter bus of MMCSM 22. The driver 0x29740 reads A:B
    as one word (A = trailing-edge time, B = leading-edge time of the last pulse), writes a
    marker into A to see the next capture, and keeps 32-bit times by extending the MMCSM 22
    counter (0x2828C, RAM table 0x80856C). Period and high time come out in 0.1 us (x10 of the
    1 MHz counter), duty = high * 1024 / period (0x11E7A0), valid 0x2E-0x3C6.

    Clocks: MCPSM (0x306816) divides the 56 MHz clock by PSL (7 -> 8 MHz); each MMCSM divides
    by 256 - CP (SM6 CP=FF -> 8 MHz, SM22 CP=F8 -> 1 MHz).
    """
    BASE = B + 0x306000

    def __init__(self, cpu, regs, pedal_hz=200.0, pedal_duty=0.10):
        self.cpu, self.regs = cpu, regs
        self.offset = {}
        for sm in (6, 7, 8, 22, 23, 24):
            a = self.BASE + 8 * sm
            regs.rhook[a] = self.counter_read(sm)
            regs.whook[a] = self.counter_write(sm)
        self.sm = 27
        a = self.BASE + 8 * self.sm
        regs.rhook[a] = self.ab_read
        regs.rhook[a + 2] = self.ab_read
        regs.whook[a] = self.a_write
        self.a_mark = None            # (value, time written) of the software's marker in A
        self.flag_clear_t = 0.0
        regs.rhook[self.BASE + 0xC40] = self.sr1_read
        regs.whook[self.BASE + 0xC40] = self.sr1_write
        self.pedal_hz, self.pedal_duty = pedal_hz, pedal_duty

    def now(self):
        return self.cpu.icount / me9hw.CPU_HZ

    def rate(self, sm):
        psl = self.regs._raw(self.BASE + 0x816, 2) & 0xF
        pre = 16 if psl == 0 else max(psl, 2)
        cp = self.regs._raw(self.BASE + 8 * sm + 6, 2) & 0xFF
        return me9hw.CPU_HZ / pre / (256 - cp)

    def ticks(self, sm, t=None):
        t = self.now() if t is None else t
        return int(t * self.rate(sm)) + self.offset.get(sm, 0)

    def counter_read(self, sm):
        def rd(a, n):
            return self.ticks(sm) & 0xFFFF
        return rd

    def counter_write(self, sm):
        def wr(a, n, v):
            self.offset[sm] = self.offset.get(sm, 0) + ((v & 0xFFFF) - (self.ticks(sm) & 0xFFFF))
        return wr

    # -- PWM pedal -------------------------------------------------------------------------
    def last_pulse(self, t):
        """(leading, trailing) times of the last pulse completed by time t."""
        P = 1.0 / self.pedal_hz; H = P * self.pedal_duty
        k = int((t - H) // P)
        return k * P, k * P + H

    def ab(self):
        t = self.now()
        lead, trail = self.last_pulse(t)
        if self.a_mark is not None and trail < self.a_mark[1]:
            a = self.a_mark[0]                   # no capture since the marker was written
        else:
            a = self.ticks(22, trail) & 0xFFFF
        return a, self.ticks(22, lead) & 0xFFFF

    def ab_read(self, a, n):
        A, Bv = self.ab()
        if n == 4: return A << 16 | Bv
        return A if a == self.BASE + 8 * self.sm else Bv

    def a_write(self, a, n, v):
        if n == 4: v >>= 16
        self.a_mark = (v & 0xFFFF, self.now())

    def sr1_read(self, a, n):
        lead, trail = self.last_pulse(self.now())
        flag = 1 << (self.sm - 16) if trail >= self.flag_clear_t else 0
        return (self.regs._raw(a, 2) & ~(1 << (self.sm - 16))) | flag

    def sr1_write(self, a, n, v):
        if not v & (1 << (self.sm - 16)):
            self.flag_clear_t = self.now() + 1e-9
        self.regs._store(a, 2, v & ~(1 << (self.sm - 16)))


class CamPhasers:
    """Intake and exhaust cam phasers (CVVT) following the program's own solenoid outputs.

    Outputs (P010E500, found from code): logical PWM output channel 3 = intake cam solenoid,
    4 = exhaust (0x129D20: `lhz r3,X(r13) / li r4,10000 / bl scale / ... li r3,3 / li r5,0x3C /
    bl 0x28334`); the hardware duty written to the MIOS (MDASM11 / MDASM30, table 0xF5B34) is
    that RAM duty scaled to 0.01 % (65536 = 100 %), except during an actuator test (0xFBB08),
    which the bench never runs. find_duty() finds X for both channels by that code.

    Plant: target angle = clip((duty - D0) / (D1 - D0)) * RANGE degrees crank, followed with a
    first-order lag TAU. Both cams' edges come earlier with duty (16 Dec 2026: with the exhaust
    edges moving later, the program's exhaust controller ran to 94 % duty within 2 s, the error
    grew to -193 deg and it switched cam control off; with them moving earlier it settles to
    within 0.1 deg of its set point, P010E500 warm restart at 2500 rpm / 40 % pedal).
    At the 6.25 % the programs give with cam control off, both sit at their stop (0).
    Assumed numbers (not measured): D0 20 %, D1 80 %, RANGE 50 deg, TAU 0.1 s.
    """
    D0, D1, RANGE, TAU = 0.20, 0.80, 50.0, 0.10
    SIGN = {9: -1.0, 10: -1.0}             # TPU A ch9 intake, ch10 exhaust: edges earlier with duty

    def __init__(self, bus, flash, cpu, dt=0.001):
        self.b, self.cpu, self.dt = bus, cpu, dt
        self.duty_off = find_duty(flash)     # {9: X intake, 10: X exhaust} or None
        self.angle = {9: 0.0, 10: 0.0}
        self.duty = {9: 0.0, 10: 0.0}

    def tick(self):
        if not self.duty_off: return
        r13 = self.cpu.r[13] & 0xFFFFFFFF
        if not r13: return
        for ch, x in self.duty_off.items():
            d = self.b.rd16((r13 + x) & 0xFFFFFFFF) / 65536.0
            self.duty[ch] = d
            tgt = max(0.0, min(1.0, (d - self.D0) / (self.D1 - self.D0))) * self.RANGE
            self.angle[ch] += (tgt - self.angle[ch]) * min(1.0, self.dt / self.TAU)

    def offset(self, ch):
        return self.SIGN.get(ch, 1.0) * self.angle.get(ch, 0.0)


def find_duty(flash):
    """{9: X, 10: X}: r13 offsets of the intake / exhaust cam solenoid duty words, from the code
    that hands them to PWM output channels 3 and 4 (lhz r3,X(r13) / li r4,0x2710 / bl, and later
    li r3,3|4 / li r5,0x3C)."""
    import struct
    n = min(len(flash), 0x200000)
    w = struct.unpack_from('>%dI' % (n // 4), flash, 0)
    out = {}
    for i in range(len(w) - 40):
        if w[i] >> 16 == 0x3860 and (w[i] & 0xFFFF) in (3, 4) and w[i + 1] == 0x38A0003C:
            ch = 9 if w[i] & 0xFFFF == 3 else 10
            if ch in out: continue
            for k in range(1, 30):              # the duty read before it, nearest first
                u, v = w[i - k], w[i - k + 1]
                if u >> 26 == 40 and (u >> 21) & 31 == 3 and (u >> 16) & 31 == 13 and v == 0x38802710:
                    d = u & 0xFFFF; out[ch] = d - 0x10000 if d & 0x8000 else d; break
    return out if len(out) == 2 else None
