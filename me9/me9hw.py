"""
Minimal ME9 hardware behaviour for the boot, added one stall at a time (see ME9_P010E500.md,
"Boot log"). Each register model names the stall it resolves.
"""
import collections
import os
import periph

B = periph.BASE

# Clocks, derived from what the boot programs (PLL setup 0x11634):
#   PLPRCR = 0x00D050C4: MF = 13, DIVF = 4. SCCR = 0x0321x700: TBS = 1, RTDIV = 1, RTSEL = 0,
#   DFNH = 0. With the 20 MHz crystal (MODCK = 001 row of Table 8-1):
#   VCO = 20 MHz / (DIVF+1) * (MF+1) * 2 = 112 MHz, system clock GCLK2 = VCO / 2 = 56 MHz.
#   TB / DEC clock TMBCLK = GCLK2 / 16 (TBS = 1) = 3.5 MHz.
#   PIT clock PITRTCLK = crystal / 256 (RTSEL = 0, RTDIV = 1) = 78.125 kHz.
# The core is counted at 1 instruction per clock (an assumption; real CPI is higher with
# flash wait states), so 1 simulated second = 56 M instructions.
XTAL_HZ = 20_000_000
CPU_HZ = 56_000_000
TB_DIV = 16                                   # instructions per TB tick
PIT_TICK = CPU_HZ * 256 // XTAL_HZ            # instructions per PIT tick (716)


def check_clocks(hw):
    """Recompute the system clock from the registers the boot wrote (for the boot report)."""
    plprcr = hw.plprcr.v; sccr = hw.regs._raw(B + 0x2FC280, 4)
    mf = plprcr >> 20; divf = plprcr & 0x1F; dfnh = sccr & 7
    gclk2 = XTAL_HZ / (divf + 1) * (mf + 1) * 2 / 2 / (1 << dfnh)
    tbs = sccr >> 25 & 1
    return dict(plprcr=plprcr, sccr=sccr, mf=mf, divf=divf, gclk2=gclk2,
                tmbclk=gclk2 / 16 if tbs else None)


class Reg:
    """A 32-bit register reached by byte, half-word or word accesses: get() -> value,
    put(value, write_mask) on writes (write_mask covers the bytes written)."""
    def __init__(self, regs, off, get, put=None):
        self.a = B + off; self.get, self.put = get, put
        for i in range(4):
            regs.rhook[self.a + i] = self.read
            regs.whook[self.a + i] = self.write

    def read(self, a, n):
        sh = 8 * (4 - n - (a - self.a))
        return (self.get() >> sh) & ((1 << (8 * n)) - 1)

    def write(self, a, n, v):
        if self.put is None: return
        sh = 8 * (4 - n - (a - self.a)); m = ((1 << (8 * n)) - 1) << sh
        self.put((v << sh) & m, m)


class Reg32:
    """A 32-bit register: value, bits that always read 1 (`ones`), write-1-to-clear bits (`w1c`),
    read-only bits (`ro`)."""
    def __init__(self, regs, off, reset=0, ones=0, w1c=0, ro=0):
        self.v = reset; self.ones, self.w1c, self.ro = ones, w1c, ro | ones
        a = B + off
        for i in range(4):
            regs.rhook[a + i] = self.read
            regs.whook[a + i] = self.write
        self.a = a

    def read(self, a, n):
        v = self.v | self.ones
        sh = 8 * (4 - n - (a - self.a))
        return (v >> sh) & ((1 << (8 * n)) - 1)

    def write(self, a, n, val):
        sh = 8 * (4 - n - (a - self.a)); m = ((1 << (8 * n)) - 1) << sh
        val = (val << sh) & m
        cleared = val & self.w1c
        keep = self.ro | self.w1c
        self.v = (self.v & (keep | ~m)) | (val & ~keep & m)
        self.v &= ~cleared


class Hardware:
    def __init__(self, cpu, regs, bus):
        self.cpu, self.regs, self.bus = cpu, regs, bus
        cpu.tb_div = TB_DIV
        self.on_reset = None                      # optional callback(reason, pc)
        # Stall 1 (0x1180C): PLL relock. PLPRCR: SPLS (bit 15) reads 1 = locked; LOCSS (14) and
        # SPLSS (16) are write-1-to-clear and stay clear (the PLL never loses lock here).
        self.plprcr = Reg32(regs, 0x2FC284, ones=0x00010000, w1c=0x00028000)

        # Stall 2 (0x149EC): the boot starts TPU function 0xF on every channel of TPU3_A and _B
        # (CFSR = 0xFFFFFFFF, HSRR = 0x55555555, param2 = 12) and waits until each channel's
        # param3 >= 12. Stub of that microcode service: on a host service request, function 0xF
        # copies param2 to param3; every request is cleared at once (serviced).
        self.tpus = [Tpu(regs, base) for base in (0x304000, 0x304400)]
        # Stall 5 (0xF9370 / 0x2A328): QSPI transfers wait for SPSR[SPIF]. Queues complete at
        # once: SPIF set, SPE cleared, receive RAM unchanged (no SPI devices yet).
        self.qspi = Qspi(regs)
        # Stall 8 (reset request 0x139 from the monitoring state machine 0xD1D1C): the QSPI
        # monitoring module on PCS 1 answers status (question, error counter) and grades answers.
        self.monitor = self.qspi.devices[1] = Monitor(bus, cpu)
        # Other QSPI devices, identified from their command words (see SpiEeprom / Cj125):
        # PCS 0 = serial EEPROM (05 RDSR, 03 READ), PCS 4 = CJ125-type wideband lambda IC
        # (48 IDENT, 56/6C INIT_REG1, 5A/7E INIT_REG2, 78 DIAG). PCS 3 and 6 are not
        # identified yet and read back 0.
        self.eeprom = self.qspi.devices[0] = SpiEeprom()
        self.cj125 = self.qspi.devices[4] = Cj125()
        # PCS 7 = knock signal IC (see KnockIc). Without it the programs' knock-IC check fails
        # five times and sets its fault path (P010E500 index 0x5C, 0x8026B0).
        self.knock = self.qspi.devices[7] = KnockIc()
        # PCS 2 = ignition output stage diagnosis (older programs: P010BB00 / C900 / CA10 read it
        # with A5A5 5A5A, 2 status bits per coil; 3 = no fault). Without it the five "Errorbuffer
        # ignition circuit" paths fail.
        self.ignstage = self.qspi.devices[2] = IgnStage()
        # Stall 8b (shutoff-path test in the same state machine, states 3/6): the ECU drives
        # MPIOSM bit 1 (its pin 8) low, waits 70 TB ticks and reads MDASM12 PIN (0x306066 bit 0).
        # Expected: 1 while the monitor's error counter is < 5 (outputs enabled), 0 when >= 5.
        self.shutoff = ShutoffPath(regs, self.monitor)
        # Stall 9 (reset request 0x13E from 0x24D50 at ~9.3M): the application checks the DPTRAM
        # signature (DPTMCR MISF/MISEN, MISRH:MISRL) against the value in its microcode record.
        self.dptram = Dptram(regs, bus)
        # Key-on: without terminal 15 the ECU runs ~2.5 s, goes through after-run and parks in
        # its power-down loop (P010E500 0xDA654). KL15 is MPIOSM pin 11 (MPIOSMDR 0x306100,
        # 0x0800): driver table 0xF50C0 entry 2 reads MPIOSMDR into 0x7F99E0, bit 11 becomes
        # the raw flag 0x7FA83D (0x1290AC) and, debounced, B_KL15 0x7FB0AA (identifier 0x1064).
        self.pins = MpioPins(regs, kl15=True)
        self.supply = SupplyPin(regs)
        # Digital input 8 = MPIOSMDR bit 3 (input table 0xF5044 entry 08 02 03): the monitoring
        # module's output-stage shutoff line, read back. High = output stages enabled, i.e. the
        # module's error counter is below 5; low while the counter is 5 or more (power-up until
        # the program's first answers bring it down, or after wrong / mistimed answers). What
        # the program does with it (P010E500 0xB7180, every 10 ms):
        #  - line high: nothing (debounce r13-0x4AC8 = 1).
        #  - line low and the start-up exchange over (r13-0x5B15 = 0, it is 1 during the init
        #    burst, when the line is expected low): after the debounce it starts its shutoff-
        #    path check: r13-0x4874 = 0xAAAAAAAA, all output stages off (0x116354(6, 0xFF)),
        #    injection cut r13-0x586A = 1, then the result word r13-0x3EA0: 0xB5B5B5B5 if the
        #    monitoring module explains it (state 0x45A2 > 4 or failed exchanges r13-0x7D70 > 2),
        #    else 0xC7C7C7C7 if the output-stage diagnosis (0x317F4(0x10)) reads the stages off,
        #    0x94949494 if not.
        #  - while checking: line low keeps the stages off; line high again for 2 passes ends
        #    it with a restart through the shutdown routine 0xF8800, reason 0x195 after
        #    0xC7C7C7C7, 0x73 otherwise.
        # Held at 0 (as before 16 Dec 2026), the check ran 0.11 s after key-on and failed
        # (0x94949494): injection cut, wastegate output held (0x140FAC), fault path 0xC8.
        # ME9_DIN8=0 restores that.
        if os.environ.get('ME9_DIN8', '1') != '0':
            self.pins.feedback = lambda: self.monitor.ec < 5
        # Reset requests: the shutdown routine (P010E500 0xF8800) stores its reason, then loops
        # writing 0x2222 to 0x704002 until the external watchdog resets the CPU. Seen here as
        # that write; the reason is in r31 at that point.
        self.reset_requests = []
        regs.whook[B + 0x304002] = self.tpu_stop
        # Stall 6 (0xCDAB0, shutdown 0x18F): the OS runs its high-priority tasks from the PIT
        # interrupt (activation writes PISCR = level | PIE | PTE with PITC = 0) through the
        # enhanced interrupt controller and BBCMCR[EIR] (EIBADR branch table, SIVEC).
        self.intc = Intc(cpu, regs)
        self.pit = Pit(cpu, regs, self.intc)
        # Stall 7 (no stop; the application idles in its background checksum task with no
        # periodic tasks): the OS tick is the time-base reference interrupt (TBSCR = level 5,
        # REFAE | REFBE, TBREFA/B moved ahead by each tick).
        self.tbref = TbRef(cpu, regs, self.intc)


def _hw_tpu_stop(self, a, n, v):
    self.regs._store(a, n, v)
    if v & 0xFFFF == 0x2222 and n in (2, 4):
        if not self.reset_requests or self.reset_requests[-1][2] != self.cpu.icount:
            self.reset_requests.append((self.cpu.r[31], self.cpu.pc, self.cpu.icount))
            if self.on_reset: self.on_reset(self.cpu.r[31], self.cpu.pc)


Hardware.tpu_stop = _hw_tpu_stop


class Intc:
    """USIU interrupt controller, regular and enhanced (SIUMCR[EICEN]) modes. Sources call
    level(n, on) for the eight internal levels; ext(n, on) for IRQ pins (unused so far)."""
    LVL_REG = [1, 3, 5, 7, 9, 11, 13, 15]                    # SIPEND bit of level n
    LVL_EIC = [1, 7, 13, 19, 25, 31, 37, 43]                 # SIPEND2:SIPEND3 bit of level n
    def __init__(self, cpu, regs):
        self.cpu, self.regs = cpu, regs
        self.levels = 0; self.imb = 0                        # level bits, IMB IRQ 0..31 bits
        self.simask = self.simask2 = self.simask3 = 0
        self.sources = []                                    # objects with .poll() before reads
        Reg(regs, 0x2FC010, lambda: self.pend_reg())
        Reg(regs, 0x2FC014, lambda: self.simask, self._w('simask'))
        Reg(regs, 0x2FC01C, self.vec)
        Reg(regs, 0x2FC040, lambda: self.pend_eic() >> 16 & 0xFFFFFFFF)
        Reg(regs, 0x2FC044, lambda: (self.pend_eic() & 0xFFFF) << 16)
        Reg(regs, 0x2FC048, lambda: self.simask2, self._w('simask2'))
        Reg(regs, 0x2FC04C, lambda: self.simask3, self._w('simask3'))
        cpu.irq = self.pending; cpu.sivec = self.vec
        self.taken = 0

    def _w(self, name):
        def put(v, m): setattr(self, name, (getattr(self, name) & ~m) | v)
        return put

    def eic(self): return bool(self.regs._raw(B + 0x2FC000, 4) & 0x20)    # SIUMCR[EICEN]

    def pend_reg(self):
        v = 0
        for n in range(8):
            if self.levels >> n & 1: v |= 0x80000000 >> self.LVL_REG[n]
        return v

    def pend_eic(self):
        """48-bit SIPEND2:SIPEND3 (bit 0 = MSB of SIPEND2)."""
        for s in self.sources: s.poll()
        v = 0
        for n in range(8):
            if self.levels >> n & 1: v |= 1 << (47 - self.LVL_EIC[n])
        imbbits = [2, 3, 4, 5, 8, 9, 10, 11, 14, 15, 16, 17, 20, 21, 22, 23, 26, 27, 28, 29,
                   32, 33, 34, 35, 38, 39, 40, 41, 44, 45, 46, 47]
        for i in range(32):
            if self.imb >> i & 1: v |= 1 << (47 - imbbits[i])
        return v

    def active(self):
        """Lowest priority number of an unmasked pending request, or None."""
        if self.eic():
            p = self.pend_eic() & ((self.simask2 << 16) | (self.simask3 >> 16))
            if not p: return None
            return 47 - (p.bit_length() - 1)
        for s in self.sources: s.poll()
        p = self.pend_reg() & self.simask
        if not p: return None
        return 31 - (p.bit_length() - 1)

    def pending(self):
        for src in self.sources: src.poll()
        if not (self.levels or self.imb): return False      # fast path, checked every 32 insns
        return self.active() is not None

    def vec(self):
        n = self.active()
        if n is None: return 0x3C000000 if not self.eic() else 0
        self.taken += 1
        return (n * 4) << 24


class Pit:
    """Periodic interrupt timer. Counts PITC+1 ticks of `TICK` instructions (PITRTCLK) and
    then sets PISCR[PS], requesting an interrupt at level PIRQ when PIE is set."""
    TICK = PIT_TICK
    def __init__(self, cpu, regs, intc):
        self.cpu, self.intc = cpu, intc
        self.piscr = 0; self.pitc = 0; self.due = None
        Reg(regs, 0x2FC240, lambda: (self.piscr << 16), self.put_piscr)
        Reg(regs, 0x2FC244, lambda: self.pitc << 16, self.put_pitc)
        intc.sources.append(self)

    def put_pitc(self, v, m):
        self.pitc = ((self.pitc << 16 & ~m) | v) >> 16 & 0xFFFF

    def put_piscr(self, v, m):
        if not m & 0xFFFF0000: return
        v >>= 16
        ps = self.piscr & 0x80
        if v & 0x80: ps = 0                                # PS: write 1 to clear
        was_on = self.piscr & 1
        self.piscr = (v & 0xFF07) | ps
        if not v & 1: self.due = None
        elif not was_on:                                  # PTE 0 -> 1: start counting
            self.due = self.cpu.icount + (self.pitc + 1) * self.TICK
        self.update()

    def poll(self):
        due = self.due
        if due is not None and self.cpu.icount >= due:
            self.piscr |= 0x80
            self.due = self.cpu.icount + (self.pitc + 1) * self.TICK       # reloads from PITC
            self.update()

    asserted = 0
    def update(self):
        lvl = self.piscr >> 8
        bits = 0
        if self.piscr & 0x80 and self.piscr & 4:
            for n in range(8):
                if lvl & (0x80 >> n): bits |= 1 << n
        self.intc.levels = (self.intc.levels & ~self.asserted) | bits
        self.asserted = bits


class Qspi:
    """QSMCM QSPI master. A queue (SPCR2 NEWQP..ENDQP) completes as soon as SPE is set: each
    entry's command byte (COMD.RAM, PCS in bits 3:0) routes its TRAN.RAM word to a device model
    and the device's reply goes to REC.RAM; then SPIF is set and SPE cleared."""
    SPCR1, SPCR2, SPSR = B + 0x30501A, B + 0x30501C, B + 0x30501F
    REC, TRAN, COMD = B + 0x305140, B + 0x305180, B + 0x3051C0

    def __init__(self, regs):
        self.regs = regs; self.queues = 0
        self.devices = {}                     # PCS value -> object with xfer([tx words]) -> [rx]
        self.traffic = {}                     # PCS -> frames seen (for the report)
        regs.whook[self.SPCR1] = self.spcr1
        regs.whook[self.SPCR1 - 2] = self.spcr01      # 32-bit write of SPCR0:SPCR1

    def spcr01(self, a, n, v):
        if n == 4:
            self.regs._store(a, 2, v >> 16); self.spcr1(self.SPCR1, 2, v & 0xFFFF)
        else:
            self.regs._store(a, n, v)

    def spcr1(self, a, n, v):
        if n == 2 and v & 0x8000:
            self.queues += 1
            self.run_queue()
            spsr = self.regs._raw(self.SPSR, 1)
            endqp = self.regs._raw(self.SPCR2, 2) >> 8 & 0x1F
            self.regs._store(self.SPSR, 1, (spsr | 0x80) & 0xE0 | endqp)
            v &= 0x7FFF
        self.regs._store(a, n, v)

    def run_queue(self):
        r = self.regs; sp2 = r._raw(self.SPCR2, 2)
        i = sp2 & 0x1F; end = sp2 >> 8 & 0x1F
        idx = []
        while True:
            idx.append(i)
            if i == end or len(idx) == 32: break
            i = (i + 1) & 31
        # group consecutive entries by chip select; each group is one frame for that device
        groups = []
        for i in idx:
            pcs = r._raw(self.COMD + i, 1) & 0xF
            if groups and groups[-1][0] == pcs: groups[-1][1].append(i)
            else: groups.append((pcs, [i]))
        for pcs, ents in groups:
            tx = [r._raw(self.TRAN + 2 * i, 2) for i in ents]
            self.traffic[pcs] = self.traffic.get(pcs, 0) + 1
            dev = self.devices.get(pcs)
            rx = dev.xfer(tx) if dev else [0] * len(tx)
            for i, w in zip(ents, rx): r._store(self.REC + 2 * i, 2, w & 0xFFFF)


class IgnStage:
    """Ignition output stage on QSPI PCS 2 (P010C900: read at 0x2F3EC, decoded at 0x2F450).
    The ECU sends A5A5 5A5A; the 32-bit reply carries 2 status bits per coil: coil 1 = word 0
    bit 0 : word 1 bit 15, coil 2 = word 1 bits 14:13, coil 3 = 12:11, coil 4 = 10:9,
    coil 5 = 8:7. Status 3 = no fault (0, 1, 2 count up the three fault types of 0x16A784).
    The model reports every coil healthy: all ones."""
    def __init__(self): self.frames = 0
    def xfer(self, tx):
        self.frames += 1
        return [0xFFFF] * len(tx)


def find_monitor_table(flash):
    """Code match for the ECU's answer lookup (P010E500 0x1A2368):
         cmpwi r3,0x10 / bge / addi r4,r13,TABLE / slwi r5,r3,2 / lbz r10,ADJ(r13)
    Returns the (TABLE, ADJ) offsets from r13, or the P010E500 values if not found."""
    import struct
    i = flash.find(bytes.fromhex('2c030010'))
    while i >= 0:
        if i % 4 == 0 and i + 20 <= len(flash):
            w = struct.unpack_from('>5I', flash, i)
            if w[1] >> 16 == 0x4080 and w[2] >> 16 == 0x388D and w[3] == 0x5465103A and w[4] >> 16 == 0x894D:
                sx = lambda v: (v & 0xFFFF) - 0x10000 if v & 0x8000 else v & 0xFFFF
                return sx(w[2]), sx(w[4])
        i = flash.find(bytes.fromhex('2c030010'), i + 1)
    return 0x79CA, 0x475E


class Monitor:
    """External monitoring module on QSPI PCS 1 (16-bit words: command byte, data byte).

    What the ECU side shows (state machine 0xD1D1C, driver 0x10CA9C / 0x10CBA8 / 0x10CC28):
      frame = 4 answer words + E800 CC00 EA00. Answer words are F0xx (xx = answer byte, the
      ECU's answer to the current question) or C000 (a status poll without an answer).
      The ECU reads the status from rx words 4 and 5: status = rx5 << 8 | rx4 & 0xFF.
      Status bits 3:0 = question, bits 6:4 = error counter.
      The ECU's answer to question q is table[q] (two half-words at r13+0x79CA + 4q), the first
      plus and the second minus 8 * (byte r13+0x475E).
    Model: the error counter starts at 7; a right answer lowers it by 1, a wrong one raises it
    (max 7); the question steps q+1 mod 16 after each answer. Answers are graded against the
    ECU's own table. Time window (WINDOW, from 16 Dec 2026; ME9_MONITOR_WINDOW=0: off): once the
    counter has first reached 0 (end of the init burst, answers 2 ms apart), an answer less than
    70 ms after the previous one counts as wrong (+1) and one more than 90 ms after counts +2.
    This is what the ECU's own start-up test predicts (state machine 0xD1958..0xD1C90: normal
    period 72 ms + 8 = 80 ms, the "early" test 52 ms -> prediction +1, the "late" test 92 ms ->
    prediction +2, the zero-answer test -> +1); with it the ECU's failed-exchange counter
    r13-0x7D70 stays 0 on all 8 P1 programs."""
    def __init__(self, bus, cpu=None):
        self.bus = bus; self.cpu = cpu; self.q = 0; self.ec = 7
        self.tab_off, self.adj_off = find_monitor_table(bus.flash)
        self.right = self.wrong = 0; self.log = []
        self.t_last = None; self.timing_errors = 0; self.armed = False
        import os
        if os.environ.get('ME9_MONITOR_WINDOW', '1') == '0': self.WINDOW = None   # the old untimed model

    table = None
    def expected(self, q):
        # The module's answer table is fixed. The ECU keeps its copy in RAM offset by the byte
        # adj = r13+0x475E (answer = word0 + 8*adj, word1 - 8*adj), and that copy is cleared
        # later while the ECU keeps sending the same answers. So the table is taken once, the
        # first time the RAM copy is filled, with the offset removed.
        if self.table is None:
            r13 = self.cpu.r[13] if self.cpu else 0x7FFFF0
            rd16 = self.bus.rd16; t = (r13 + self.tab_off) & 0xFFFFFFFF
            adj = self.bus.rd8((r13 + self.adj_off) & 0xFFFFFFFF) * 8
            tab = [(rd16(t + 4 * k), rd16(t + 4 * k + 2)) for k in range(16)]
            if any(a or b for a, b in tab):
                tab = [((a + adj) & 0xFFFF, (b - adj) & 0xFFFF) for a, b in tab]
            if not any(a or b for a, b in tab): return None
            self.table = tab
        h1, h2 = self.table[q]
        return [h1 >> 8, h1 & 0xFF, h2 >> 8, h2 & 0xFF]

    # Status read C000 C800 E400 (P010E500 0xD98E4 / 0x179D80, reply read at 0x30524): every
    # reply word must carry 0x2A in bits 13:8; the data bytes go to 0x44B0, 0x44B1 and 0x44AF.
    # 0x44AF bits 0-5 are three pairs of "output path OK" flags; while one stays clear the
    # program sets the "group of three" fault paths (P010E500 0x8B / 0x8C / 0x8D, 0xBDFE4).
    # Bit 7 is checked by the torque monitoring path (P010E500 0x4F, 0xD8ECC / 0x172720).
    # The model reports them all OK (0xBF; bit 6 unknown, left 0); the C0 / C8 bytes are
    # answered 0 (meaning unknown).
    STATUS_READ = (0xC0, 0xC8, 0xE4)
    # Status bits 13:8 (rx word 5, low 6 bits): the ECU counts every status whose bits 13:8 are
    # not 0x30 as a failed exchange (P010E500 0xD1A44: cmpwi 0x30, else fail counter
    # r13-0x7D70 += 1; at >= 5 it sets r13-0x5B18, one of the injection cut-off reasons at 0xA7B28).
    RX5 = 0x30
    WINDOW = (0.070, 0.090)
    STATUS_REPLY = (0x2A00, 0x2A00, 0x2ABF)
    disturb = None              # fn() -> True: grade the next answer wrong (fault injection)

    def xfer(self, tx):
        rx = [0] * len(tx)
        if tuple(w >> 8 for w in tx) == self.STATUS_READ:
            return list(self.STATUS_REPLY)
        if len(tx) >= 6 and tx[4] >> 8 == 0xE8:
            if all(w >> 8 == 0xF0 for w in tx[:4]):           # an answer
                got = [w & 0xFF for w in tx[:4]]; exp = self.expected(self.q)
                if exp is None: exp = got                       # no table yet: accept
                ok = got == exp
                if self.WINDOW and self.cpu is not None:        # answer time window (seconds)
                    t = self.cpu.icount / CPU_HZ
                    late = False
                    if self.armed and self.t_last is not None and not (self.WINDOW[0] <= t - self.t_last <= self.WINDOW[1]):
                        ok = False; self.timing_errors += 1; late = t - self.t_last > self.WINDOW[1]
                    self.t_last = t
                else:
                    late = False
                if self.disturb is not None and self.disturb(): ok = False      # test hook
                if ok: self.right += 1; self.ec = max(0, self.ec - 1)
                else: self.wrong += 1; self.ec = min(7, self.ec + (2 if late else 1))
                if self.ec == 0: self.armed = True                # init phase over: window applies
                if len(self.log) < 400: self.log.append((self.q, got, exp, ok, self.ec))
                self.q = (self.q + 1) & 15
            rx[4] = (self.ec << 4) | self.q
            rx[5] = self.RX5
        return rx


class Tpu:
    """TPU3 host interface only: HSRR requests are serviced immediately (no microcode)."""
    def __init__(self, regs, off):
        self.regs = regs; self.a = B + off
        for o in (0x18, 0x1A):
            regs.whook[self.a + o] = self.hsrr_write
        self.serviced = 0
        self.on_hsr = None            # engine model: on_hsr(tpu_base, ch, fn, hs) after service
        regs.whook[self.a + 0x28] = self.mcr2_write
        self.soft_resets = 0

    def mcr2_write(self, a, n, v):
        # Stall 3 (0x1971A8, app TPU init error 0x33 "channel in use"): the boot ends its TPU
        # test with TPUMCR2[SOFT_RST] (0x80) pulses (0x18488); a soft reset clears the channel
        # registers (CIER, CFSR, HSQR, HSRR, CPR, CISR); parameter RAM is kept.
        if v & 0x80:
            for o in range(0x0A, 0x22): self.regs.mem.pop(self.a + o, None)
            self.soft_resets += 1
        self.regs._store(a, n, v)

    def hsrr_write(self, a, n, v):
        regs = self.regs
        # HSRR0 (0x18) holds ch 15..8, HSRR1 (0x1A) ch 7..0, 2 bits each; stw writes both
        reqs = v; nch = 16 if n == 4 else 8
        top = 7 if (n == 2 and a == self.a + 0x1A) else 15
        for i in range(nch):
            ch = top - i
            hs = (reqs >> (2 * (nch - 1 - i))) & 3
            if not hs: continue
            fn = self.function(ch)
            p = self.a + 0x100 + ch * 0x10
            if fn == 0xF:
                regs._store(p + 6, 2, regs._raw(p + 4, 2))
            elif fn == 5 and all(regs._raw(p + 2 * k, 2) == 0x00FF for k in range(8)):
                # Stall 4 (0x197C00, app TPU init error 0x13E): the app fills every parameter
                # word with 0x00FF, requests function 5 on each channel and expects 0xFF00
                # back in all of them (guess: a microcode parameter-RAM test that inverts).
                for k in range(8): regs._store(p + 2 * k, 2, 0xFF00)
            self.serviced += 1
            if self.on_hsr: self.on_hsr(self.a, ch, fn, hs)
        regs._store(a, n, 0)

    def function(self, ch):
        # CFSR0 (0x0C) holds ch 15..12, ..., CFSR3 (0x12) ch 3..0, 4 bits each
        w = self.regs._raw(self.a + 0x0C + 2 * (3 - ch // 4), 2)
        return (w >> (4 * (ch % 4))) & 0xF


class TbRef:
    """Time-base reference A/B: when the lower TB word passes TBREFx, TBSCR[REFx] is set and,
    with REFxE, an interrupt is requested at level TBIRQ. REFA/REFB are write-1-to-clear."""
    def __init__(self, cpu, regs, intc):
        self.cpu, self.intc = cpu, intc
        self.tbscr = 0; self.ref = [0, 0]; self.last = cpu.tb() & 0xFFFFFFFF; self.asserted = 0
        Reg(regs, 0x2FC200, lambda: self.tbscr << 16, self.put_tbscr)
        Reg(regs, 0x2FC204, lambda: self.ref[0], self.put_ref(0))
        Reg(regs, 0x2FC208, lambda: self.ref[1], self.put_ref(1))
        intc.sources.append(self)
        self.ticks = 0

    def put_ref(self, i):
        def put(v, m): self.ref[i] = (self.ref[i] & ~m) | v
        return put

    def put_tbscr(self, v, m):
        if not m & 0xFFFF0000: return
        v >>= 16
        st = self.tbscr & 0xC0 & ~(v & 0xC0)
        self.tbscr = (v & 0xFF3F) | st
        self.update()

    def poll(self):
        now = self.cpu.tb() & 0xFFFFFFFF; last = self.last
        if now == last: return
        span = (now - last) & 0xFFFFFFFF
        for i, bit in ((0, 0x80), (1, 0x40)):
            if 0 < ((self.ref[i] - last) & 0xFFFFFFFF) <= span:
                self.tbscr |= bit; self.ticks += 1
        self.last = now
        self.update()

    def update(self):
        t = self.tbscr; bits = 0
        if (t & 0x80 and t & 0x08) or (t & 0x40 and t & 0x04):
            lvl = t >> 8
            for n in range(8):
                if lvl & (0x80 >> n): bits |= 1 << n
        self.intc.levels = (self.intc.levels & ~self.asserted) | bits
        self.asserted = bits


class ShutoffPath:
    """Feedback of the output-stage shutoff path on MDASM12 PIN: high when the test output
    (MPIOSMDR bit 1) is low and the monitoring module has not shut the outputs off (counter < 5).
    Inferred from the ECU's checks only."""
    SCR = B + 0x306066; DR = B + 0x306100
    def __init__(self, regs, monitor):
        self.regs, self.mon = regs, monitor
        regs.rhook[self.SCR] = self.read
        regs.rhook[self.SCR - 2] = self.read32

    def pin(self):
        test_low = not self.regs._raw(self.DR, 2) & 0x0002
        return 0x8000 if test_low and self.mon.ec < 5 else 0

    def read(self, a, n):
        v = (self.regs._raw(self.SCR, 2) & 0x7FFF) | self.pin()
        return v if n == 2 else v >> 8

    def read32(self, a, n):
        if n != 4: return self.regs._raw(a, n)
        return (self.regs._raw(a, 2) << 16) | self.read(self.SCR, 2)


class SupplyPin:
    """Supply-state input on TPU B channel 8 (DIO: parameter word 0 bit 15 = pin level, at
    0x704580). The program reads it at start as digital input port 8 bit 24 (pin table at
    r13-0x400C; P010E500 0x27540 -> 0x7F99F8 bit 0x01000000) and takes 'pin low' as a power
    fail: r13-0x57B1 = 1 (0x1290DC), copied to r13-0x587E (0xF278C), so r13-0x57E0 (cam-control
    release, 0xC0F8C) stays 0. Low on a cold start (battery connected, RAM not valid); high on a
    warm restart with the supply and RAM kept (enginerun.run(warm=...))."""
    A = B + 0x304580
    def __init__(self, regs, high=False):
        self.regs, self.high = regs, high
        regs.rhook[self.A] = self.read; regs.rhook[self.A + 1] = self.read

    def read(self, a, n):
        v = self.regs._raw(self.A, 2) | (0x8000 if self.high else 0)   # low: the stored word, untouched
        if n == 2: return v
        if n == 1: return v >> 8 if a == self.A else v & 0xFF
        return (v << 16) | self.regs._raw(self.A + 2, 2)


class MpioPins:
    """MIOS MPIOSM port pins (MPIOSMDR 0x306100, MPIOSMDDR 0x306102, 1 = output): output pins
    read back what was written, input pins read the modelled pin levels."""
    DR = B + 0x306100; DDR = B + 0x306102
    KL15 = 0x0800
    def __init__(self, regs, kl15=True):
        self.regs = regs; self.inputs = self.KL15 if kl15 else 0
        regs.rhook[self.DR] = self.read; regs.rhook[self.DR + 1] = self.read

    ENABLE_FB = 0x0008          # digital input 8: output-stage enable line read back (below)
    feedback = None             # fn() -> bool (Hardware: the shutoff line); None: reads 0

    def value(self):
        ddr = self.regs._raw(self.DDR, 2)
        ins = self.inputs
        if self.feedback is not None and self.feedback(): ins |= self.ENABLE_FB
        return (self.regs._raw(self.DR, 2) & ddr) | (ins & ~ddr & 0xFFFF)

    def read(self, a, n):
        v = self.value()
        if n == 4: return (v << 16) | self.regs._raw(self.DDR, 2)
        if n == 2: return v
        return (v >> 8) & 0xFF if a == self.DR else v & 0xFF


class Dptram:
    """DPTRAM control: MISF (0x0400) reads 1 while MISEN (0x0200) is set (the MISC is taken to
    have finished a pass); MISRH:MISRL return the signature.

    The MISC polynomial is only an equation image in the manual, and simple LFSR variants did
    not reproduce the ECU's value. So the signature is the value from the ECU's own microcode
    record, returned only while the DPTRAM still holds that microcode; otherwise a CRC32 of
    the array, so a corrupted DPTRAM still fails the check.
    Record format (found by scanning the flash, P010E500: 0xDE2A4):
        +0 source address, +4 checksum, +8 size in words << 16, +0xC pointer, +0x10 signature.
    The record whose source data matches the DPTRAM at the first signature read is used."""
    MCR = B + 0x300000
    def __init__(self, regs, bus):
        self.regs, self.bus = regs, bus
        f = bus.flash; self.cands = []
        import struct
        for i in range(0, len(f) - 0x14, 4):
            src, _, sz, ptr, sig = struct.unpack_from('>5I', f, i)
            n = (sz >> 16) * 4
            if (sz & 0xFFFF) == 0 and 0x400 <= n <= 0x2000 and 0 < src < len(f) - n and ptr < len(f) \
                    and src % 4 == 0 and f[src:src + 8] != b'\xFF' * 8:
                self.cands.append((i, src, n, sig))
        self.rec = None
        regs.rhook[self.MCR] = self.mcr
        for o in range(6, 10): regs.rhook[self.MCR + o] = self.misr
        self.reads = 0

    def mcr(self, a, n):
        v = self.regs._raw(self.MCR, 2) & ~0x0400
        if v & 0x0200: v |= 0x0400
        return v if n == 2 else (v >> 8 if n == 1 else (v << 16) | self.regs._raw(a + 2, 2))

    def signature(self):
        d = self.bus.dptram
        if self.rec is None:
            f = self.bus.flash
            for c in self.cands:
                if d[:c[2]] == f[c[1]:c[1] + c[2]]: self.rec = c; break
        if self.rec is not None and d[:self.rec[2]] == self.bus.flash[self.rec[1]:self.rec[1] + self.rec[2]]:
            return self.rec[3]
        import zlib
        return zlib.crc32(bytes(d))

    def misr(self, a, n):
        self.reads += 1
        v = self.signature(); sh = 8 * (4 - n - (a - (self.MCR + 6)))
        return (v >> sh) & ((1 << (8 * n)) - 1)


class SpiEeprom:
    """95xxx-style SPI EEPROM, 16-bit address, erased (0xFF) at start. One frame is one
    chip-select period; 16-bit QSPI words carry two bytes each, MSB first."""
    def __init__(self, size=0x10000):
        self.mem = bytearray(b'\xFF' * size); self.wel = False
        self.reads = self.writes = 0; self.cmds = collections.Counter()

    def xfer(self, tx):
        out = [b for w in tx for b in (w >> 8, w & 0xFF)]
        rx = [0xFF] * len(out)
        cmd = out[0]; self.cmds[cmd] += 1
        if cmd == 0x05:                                   # RDSR: WIP = 0, WEL
            for i in range(1, len(out)): rx[i] = 0x02 if self.wel else 0x00
        elif cmd == 0x06: self.wel = True
        elif cmd == 0x04: self.wel = False
        elif cmd in (0x03, 0x02) and len(out) >= 3:
            a = (out[1] << 8 | out[2]) % len(self.mem)
            for i in range(3, len(out)):
                if cmd == 0x03: rx[i] = self.mem[a]; self.reads += 1
                elif self.wel: self.mem[a] = out[i]; self.writes += 1
                a = (a + 1) % len(self.mem)
            if cmd == 0x02: self.wel = False
        return [(rx[2 * i] << 8) | rx[2 * i + 1] for i in range(len(tx))]


class KnockIc:
    """Knock signal IC on QSPI PCS 7. The ECU sets it up (8250 0004, then B1/B2/B4 A5A5),
    loads 8100-8107 word pairs into it, and checks every reply word of its read-back: bits 13:8
    must be 0x2A (P010E500 0x2FEE8, else -0x5951 after 5 tries and fault path 0x5C at 0x171AEC).
    The model answers 0x2A00 to every word: the check passes and the data bytes read 0 (no
    knock). What the words mean beyond that is not decoded."""
    def __init__(self): self.frames = 0
    def xfer(self, tx):
        self.frames += 1
        return [0x2A00] * len(tx)


class Cj125:
    """CJ125-type wideband lambda interface: every reply is 0x28 (status OK) and a data byte.
    IDENT -> 0x63, INIT_REG1/2 read back what was written, DIAG -> 0xFF (no fault)."""
    def __init__(self):
        self.reg1 = 0x88; self.reg2 = 0x00; self.cmds = collections.Counter()

    def xfer(self, tx):
        rx = []
        for w in tx:
            c, d = w >> 8, w & 0xFF; self.cmds[c] += 1
            if c == 0x56: self.reg1 = d
            elif c == 0x5A: self.reg2 = d
            data = {0x48: 0x63, 0x6C: self.reg1, 0x7E: self.reg2, 0x78: 0xFF}.get(c, 0)
            rx.append(0x2800 | data)
        return rx
