"""C167CS on-chip peripherals for ME7 emulation (timers, CAPCOM, ADC, interrupts, PEC).

Timing model: the CPU runs instructions in small chunks; after each chunk
tick(states) advances every timer. fCPU and states-per-instruction are
approximations, good enough for task scheduling.
"""
from c167 import PSW, F_IEN, CSP

FCPU = 40_000_000
STATES_PER_INSN = 6

# interrupt control register -> trap number (C167CS)
IC_VEC = {}
for i in range(16):
    IC_VEC[0xFF78 + 2 * i] = 0x10 + i          # CC0..CC15
for i in range(12):
    IC_VEC[0xF160 + 2 * i] = 0x30 + i          # CC16..CC27
IC_VEC.update({
    0xF178: 0x3C,  # CC28
    0xF17A: 0x3D,  # T7
    0xF17C: 0x3E,  # T8
    0xF17E: 0x3F,  # PWM
    0xF186: 0x40,  # XP0 (CAN1)
    0xF18E: 0x41,  # XP1 (CAN2)
    0xF196: 0x42,  # XP2
    0xF19E: 0x43,  # XP3 (PLL)
    0xF184: 0x44,  # CC29
    0xF18C: 0x45,  # CC30
    0xF194: 0x46,  # CC31
    0xF19C: 0x47,  # S0TB
    0xFF9C: 0x20,  # T0
    0xFF9E: 0x21,  # T1
    0xFF60: 0x22,  # T2
    0xFF62: 0x23,  # T3
    0xFF64: 0x24,  # T4
    0xFF66: 0x25,  # T5
    0xFF68: 0x26,  # T6
    0xFF6A: 0x27,  # CAPREL
    0xFF98: 0x28,  # ADC end of conversion
    0xFF9A: 0x29,  # ADC overrun
    0xFF6C: 0x2A,  # S0 transmit
    0xFF6E: 0x2B,  # S0 receive
    0xFF70: 0x2C,  # S0 error
    0xFF72: 0x2D,  # SSC transmit
    0xFF74: 0x2E,  # SSC receive
    0xFF76: 0x2F,  # SSC error
})
VEC_IC = {v: k for k, v in IC_VEC.items()}

# timers
T0, T1, T0REL, T1REL, T01CON = 0xFE50, 0xFE52, 0xFE54, 0xFE56, 0xFF50
T7, T8, T7REL, T8REL, T78CON = 0xF050, 0xF052, 0xF054, 0xF056, 0xFF20
T2, T3, T4, T5, T6, CAPREL = 0xFE40, 0xFE42, 0xFE44, 0xFE46, 0xFE48, 0xFE4A
T2CON, T3CON, T4CON, T5CON, T6CON = 0xFF40, 0xFF42, 0xFF44, 0xFF46, 0xFF48
CCM = [0xFF52, 0xFF54, 0xFF56, 0xFF58, 0xFF22, 0xFF24, 0xFF26, 0xFF28]
ADCON, ADDAT, ADDAT2 = 0xFFA0, 0xFEA0, 0xF0A0
ADCIC = 0xFF98
WDT, WDTCON = 0xFEAE, 0xFFAE


def cc_reg(n):
    return 0xFE80 + 2 * n if n < 16 else 0xFE60 + 2 * (n - 16)


def cc_ic(n):
    return VEC_IC[0x10 + n] if n < 16 else VEC_IC[0x30 + (n - 16)] if n < 29 else {29: 0xF184, 30: 0xF18C, 31: 0xF194}[n]


class Periph:
    def __init__(self, cpu):
        self.cpu = cpu
        cpu.periph = self
        self.frac = {}
        self.adc_inputs = [0x200] * 16           # 10-bit raw per channel
        self.port_in = {}                        # port addr -> input value
        self.stats = {}
        self.idle_flag = False
        self.adc_busy = 0
        self.extra_tick = []                     # callables(states)
        self.sfr_log = None
        cpu.write_hooks[ADCON] = self.w_adcon
        cpu.read_hooks[ADCON] = lambda a: self.r16(a)

    # helpers -------------------------------------------------------------
    def r16(self, a):
        m = self.cpu.iram
        return m[a] | (m[a + 1] << 8)

    def w16(self, a, v):
        m = self.cpu.iram
        m[a] = v & 0xFF
        m[a + 1] = (v >> 8) & 0xFF

    def set_ir(self, ic):
        m = self.cpu.iram
        m[ic] |= 0x80

    def srvwdt(self):
        pass

    def diswdt(self):
        pass

    def idle(self):
        self.idle_flag = True

    # ADC -----------------------------------------------------------------
    def w_adcon(self, a, v, mask):
        old = self.r16(a)
        if mask != 3:
            v = (old & ~0xFF) | (v & 0xFF) if mask == 1 else (old & 0xFF) | (v & 0xFF00)
        self.w16(a, v)
        if v & 0x80:                              # ADST
            self.adc_busy = 60                     # states until done
            self.adc_scan_ch = v & 0xF
            self.w16(a, (v | 0x100) & ~0x80 if False else (v | 0x100))               # ADBSY

    def adc_done(self):
        v = self.r16(ADCON)
        mode = (v >> 4) & 3
        if mode >= 2:
            ch = self.adc_scan_ch
        else:
            ch = v & 0xF
        val = self.adc_inputs[ch] & 0x3FF
        self.w16(ADDAT, (ch << 12) | val)
        self.set_ir(ADCIC)
        if mode == 1:
            self.adc_busy = 60
        elif mode >= 2:
            if ch == 0:
                if mode == 3:
                    self.adc_scan_ch = v & 0xF
                    self.adc_busy = 60
                else:
                    self.w16(ADCON, v & ~0x180)
            else:
                self.adc_scan_ch = ch - 1
                self.adc_busy = 60
        else:
            self.w16(ADCON, v & ~0x180)

    # timers --------------------------------------------------------------
    def _cnt(self, key, states, div):
        f = self.frac.get(key, 0) + states
        n, f = divmod(f, div)
        self.frac[key] = f
        return n

    def tick(self, states):
        m = self.cpu.iram
        # CAPCOM timers T0/T1, T7/T8
        for (tmr, rel, con, sh, ic) in ((T0, T0REL, T01CON, 0, 0xFF9C), (T1, T1REL, T01CON, 8, 0xFF9E),
                                        (T7, T7REL, T78CON, 0, 0xF17A), (T8, T8REL, T78CON, 8, 0xF17C)):
            c = self.r16(con) >> sh
            if not (c & 0x40) or (c & 0x08):
                continue
            n = self._cnt(tmr, states, 8 << (c & 7))
            if not n:
                continue
            old = self.r16(tmr)
            new = old + n
            if new > 0xFFFF:
                r = self.r16(rel)
                span = 0x10000 - r
                new = r + (new - 0x10000) % span if span else r
                self.set_ir(ic)
            self.w16(tmr, new)
            self.capcom_compare(tmr, old, old + n, new)
        # GPT1 T3 (core) and T2/T4 (aux/reload)
        c3 = self.r16(T3CON)
        if c3 & 0x40 and ((c3 >> 3) & 7) == 0:
            n = self._cnt(T3, states, 8 << (c3 & 7))
            if n:
                old = self.r16(T3)
                if c3 & 0x80:   # down
                    new = old - n
                    uf = new < 0
                else:
                    new = old + n
                    uf = new > 0xFFFF
                new &= 0xFFFF
                if uf:
                    self.set_ir(0xFF62)
                    for tx, cx, ic in ((T2, T2CON, 0xFF60), (T4, T4CON, 0xFF64)):
                        cc = self.r16(cx)
                        if ((cc >> 3) & 7) == 4:       # reload mode
                            new = self.r16(tx)
                            self.set_ir(ic)
                self.w16(T3, new)
        for tx, cx, ic in ((T2, T2CON, 0xFF60), (T4, T4CON, 0xFF64)):
            cc = self.r16(cx)
            if cc & 0x40 and ((cc >> 3) & 7) == 0:
                n = self._cnt(tx, states, 8 << (cc & 7))
                if n:
                    old = self.r16(tx)
                    new = old - n if cc & 0x80 else old + n
                    if new < 0 or new > 0xFFFF:
                        self.set_ir(ic)
                    self.w16(tx, new & 0xFFFF)
        # GPT2 T6 (core), T5
        c6 = self.r16(T6CON)
        if c6 & 0x40 and ((c6 >> 3) & 7) == 0:
            n = self._cnt(T6, states, 4 << (c6 & 7))
            if n:
                old = self.r16(T6)
                if c6 & 0x80:
                    new = old - n
                    of = new < 0
                else:
                    new = old + n
                    of = new > 0xFFFF
                if of:
                    self.set_ir(0xFF68)
                    if c6 & 0x8000:          # T6SR reload from CAPREL
                        new = self.r16(CAPREL)
                self.w16(T6, new & 0xFFFF)
        c5 = self.r16(T5CON)
        if c5 & 0x40 and ((c5 >> 3) & 3) == 0:
            n = self._cnt(T5, states, 4 << (c5 & 7))
            if n:
                old = self.r16(T5)
                new = old - n if c5 & 0x80 else old + n
                if new < 0 or new > 0xFFFF:
                    self.set_ir(0xFF66)
                self.w16(T5, new & 0xFFFF)
        # ADC
        if self.adc_busy:
            self.adc_busy -= states
            if self.adc_busy <= 0:
                self.adc_busy = 0
                self.adc_done()
        for f in self.extra_tick:
            f(states)

    def capcom_compare(self, tmr, old, raw_new, new):
        """Compare channels allocated to this timer that fall in (old, raw_new]."""
        unit2 = tmr in (T7, T8)
        tsel = 1 if tmr in (T1, T8) else 0
        base = 16 if unit2 else 0
        for i in range(16):
            ccm = self.r16(CCM[(base + i) // 4])
            f = (ccm >> (4 * (i % 4))) & 0xF
            mode = f & 7
            if mode < 4:
                continue
            if ((f >> 3) & 1) != tsel:
                continue
            n = base + i
            cv = self.r16(cc_reg(n))
            hit = (old < cv <= raw_new) or (raw_new > 0xFFFF and cv <= new)
            if hit:
                self.set_ir(cc_ic(n))

    # interrupts ----------------------------------------------------------
    def pending(self):
        """Return (vector, ilvl, ic) of highest-priority enabled request above CPU level."""
        cpu = self.cpu
        m = cpu.iram
        psw = m[PSW] | (m[PSW + 1] << 8)
        if not (psw & F_IEN):
            return None
        cur = psw >> 12
        best = None
        for ic, vec in IC_VEC.items():
            b = m[ic]
            if (b & 0xC0) == 0xC0:
                ilvl = (b >> 2) & 0xF
                if ilvl > cur and ilvl:
                    key = (ilvl, b & 3)
                    if best is None or key > best[0]:
                        best = (key, vec, ic)
        return best

    def service(self):
        cpu = self.cpu
        if cpu.ext_count:
            return False
        p = self.pending()
        if not p:
            return False
        (ilvl, glvl), vec, ic = p
        m = cpu.iram
        m[ic] &= 0x7F
        # PEC: ILVL 15 -> channels 4..7 (GLVL), ILVL 14 -> 0..3
        if ilvl >= 14:
            ch = (4 if ilvl == 15 else 0) + glvl
            if self.pec(ch):
                return True
        self.stats[vec] = self.stats.get(vec, 0) + 1
        cpu.raise_trap(vec, ilvl)
        self.idle_flag = False
        return True

    def pec(self, ch):
        m = self.cpu.iram
        pecc = 0xFEC0 + 2 * ch
        c = self.r16(pecc)
        count = c & 0xFF
        if count == 0:
            return False
        bwt = c & 0x100
        inc = (c >> 9) & 3
        src = self.r16(0xFCE0 + 4 * ch)
        dst = self.r16(0xFCE2 + 4 * ch)
        if bwt:
            self.cpu.phys_write8(dst, self.cpu.phys_read8(src))
            step = 1
        else:
            self.cpu.phys_write16(dst, self.cpu.phys_read16(src))
            step = 2
        if inc == 1:
            self.w16(0xFCE2 + 4 * ch, dst + step)
        elif inc == 2:
            self.w16(0xFCE0 + 4 * ch, src + step)
        if count != 0xFF:
            count -= 1
            self.w16(pecc, (c & 0xFF00) | count)
            if count == 0:
                # transfer done: normal interrupt on next service
                return False
        return True


# ---------------------------------------------------------------- SSC / SPI
SSCCON, SSCTB, SSCRB = 0xFFB2, 0xF0B0, 0xF0B2
SSCRIC, SSCTIC, SSCEIC = 0xFF74, 0xFF72, 0xFF76
P6 = 0xFFD4


class SPIEeprom95x:
    """ST 95xxx SPI EEPROM. addr_bytes=1 -> 95040 style (A8 in command bit 3)."""
    def __init__(self, size=512, addr_bytes=1, data=None):
        self.size = size
        self.addr_bytes = addr_bytes
        self.mem = bytearray(data if data else b'\xff' * size)
        self.wel = False
        self.wip = 0
        self.sr_bp = 0
        self.reset_xfer()
        self.log = []

    def reset_xfer(self):
        self.state = 'cmd'
        self.cmd = None
        self.addr = 0
        self.need = 0
        self.wbuf = []

    def select(self, on):
        if not on:
            # end of transaction
            if self.cmd in (0x02,) and self.wel and self.wbuf:
                for a, v in self.wbuf:
                    self.mem[a % self.size] = v
                self.wel = False
                self.log.append(('write', self.wbuf[0][0], len(self.wbuf)))
            if self.cmd == 0x01 and self.wel:
                self.wel = False
            self.reset_xfer()

    def xfer(self, b):
        b &= 0xFF
        if self.state == 'cmd':
            c = b
            if self.addr_bytes == 1 and (c & 0xF7) in (0x02, 0x03):
                self.addr = (c >> 3) & 1
                c &= 0xF7
            self.cmd = c
            if c == 0x06:
                self.wel = True
            elif c == 0x04:
                self.wel = False
            elif c in (0x02, 0x03):
                self.state = 'addr'
                self.need = self.addr_bytes
                if self.addr_bytes == 2:
                    self.addr = 0
            elif c == 0x05:
                self.state = 'rdsr'
            elif c == 0x01:
                self.state = 'wrsr'
            return 0xFF
        if self.state == 'addr':
            self.addr = (self.addr << 8) | b
            self.need -= 1
            if self.need == 0:
                self.state = 'data'
                if self.cmd == 0x03:
                    self.log.append(('read', self.addr))
            return 0xFF
        if self.state == 'rdsr':
            return (self.sr_bp << 2) | (2 if self.wel else 0)
        if self.state == 'wrsr':
            self.sr_bp = (b >> 2) & 3
            return 0xFF
        if self.state == 'data':
            a = self.addr % self.size
            self.addr += 1
            if self.cmd == 0x03:
                return self.mem[a]
            if self.cmd == 0x02:
                self.wbuf.append((a, b))
                return 0xFF
        return 0xFF


class SSC:
    """SSC master with chip selects learned per port pin.

    A frame starts at the first transfer after a port pin went low and ends
    when that pin goes high again. Pins are classified from traffic:
      8-bit frame opening with an EEPROM opcode -> EEPROM
      16-bit frame of exactly 0x60 words        -> monitoring ASIC (UM)
    Unclassified pins loop MISO back to MOSI."""
    PORT_ADDRS = (0xFFC0, 0xFFC4, 0xFFC8, 0xFFCC, 0xFFD0, 0xFFD4)
    EE_OPS = (0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x0A, 0x0B)

    def __init__(self, periph):
        self.p = periph
        cpu = periph.cpu
        self.eeprom = None
        self.um = None
        self.pin_dev = {}            # (port, bit) -> device
        self.falls = []              # recently fallen pins, most recent last
        self.frame_pin = None
        self.frame_len = 0
        self.frame_w16 = False
        self.frames = {}             # pin -> count
        self.unknown = []
        cpu.write_hooks[SSCTB] = self.w_tb
        for pa in self.PORT_ADDRS:
            cpu.write_hooks[pa] = self.w_port

    def w_port(self, a, v, mask):
        p = self.p
        old = p.r16(a)
        if mask == 1:
            v = (old & 0xFF00) | (v & 0xFF)
        elif mask == 2:
            v = (old & 0x00FF) | (v & 0xFF00)
        p.w16(a, v)
        fell = old & ~v & 0xFFFF
        rose = ~old & v & 0xFFFF
        if fell and self.frame_pin is not None and self.frame_len:
            self.end_frame()
        b = 0
        while fell >> b:
            if (fell >> b) & 1:
                pin = (a, b)
                if pin in self.falls:
                    self.falls.remove(pin)
                self.falls.append(pin)
            b += 1
        if self.frame_pin and self.frame_pin[0] == a and (rose >> self.frame_pin[1]) & 1:
            self.end_frame()

    def end_frame(self):
        pin = self.frame_pin
        dev = self.pin_dev.get(pin)
        if dev is None and self.frame_w16 and self.frame_len == 0x60 and self.um is not None \
                and self.um not in self.pin_dev.values():
            self.pin_dev[pin] = self.um
            self.um.select(False)          # finishes the upload frame bookkeeping
        elif dev is not None:
            dev.select(False)
        self.frames[pin] = self.frames.get(pin, 0) + 1
        self.frame_pin = None
        self.frame_len = 0

    def w_tb(self, a, v, mask):
        p = self.p
        p.w16(a, v)
        con = p.r16(SSCCON)
        w16 = (con & 0xF) > 7
        if self.frame_pin is None or self.frame_len == 0:
            pin = None; known = None
            for cand in reversed(self.falls):
                # a chip select is an output (DPx = 1); input pins (crank, cams, PWM inputs)
                # toggle on their own and must not be taken for one
                if not ((p.r16(cand[0] + 2) >> cand[1]) & 1):
                    continue
                if not ((p.r16(cand[0]) >> cand[1]) & 1):
                    if pin is None: pin = cand
                    if known is None and cand in self.pin_dev: known = cand
            # A chip select already learned and still low wins over a plain output that fell
            # later: on 50GPHJ P7.2 / P7.7 sometimes fall between the ASIC's select (P6.4) and
            # its first word, and the whole 96-word frame went to "no device" (loopback). The
            # ECU then read its own words as the ASIC's question: a q slip, 0x30335D +3.
            if known is not None: pin = known
            self.frame_pin = pin
            self.frame_len = 0
            self.frame_w16 = w16
            dev = self.pin_dev.get(pin)
            if dev is None and not w16 and (v & 0xFF) in self.EE_OPS and self.eeprom is not None \
                    and self.eeprom not in self.pin_dev.values():
                self.pin_dev[pin] = dev = self.eeprom
            if dev is None and w16 and self.um is not None and self.um not in self.pin_dev.values():
                self.um.select(True)       # provisional: track a possible upload frame
            if dev is not None:
                dev.select(True)
        self.frame_len += 1
        dev = self.pin_dev.get(self.frame_pin)
        if dev is None and w16 and self.um is not None and self.um not in self.pin_dev.values():
            rx = self.um.xfer(v)          # behaves as loopback until classified
        elif dev is not None:
            rx = dev.xfer(v)
        else:
            rx = v
            self.unknown.append(v)
        p.w16(SSCRB, rx & (0xFFFF if w16 else 0xFF))
        p.w16(SSCCON, con & ~0x1000)
        p.cpu.iram[SSCRIC] |= 0x80
        p.cpu.iram[SSCTIC] |= 0x80


PORTS = {'P2': (0xFFC0, 0xFFC2), 'P3': (0xFFC4, 0xFFC6), 'P4': (0xFFC8, 0xFFCA),
         'P6': (0xFFCC, 0xFFCE), 'P7': (0xFFD0, 0xFFD2), 'P8': (0xFFD4, 0xFFD6)}


def install_ports(periph, inputs=None):
    """Port pin reads = output latch where DPx=1 (output), pin input where DPx=0."""
    periph.pin_in = {a: 0 for a, _ in PORTS.values()}
    if inputs:
        periph.pin_in.update(inputs)
    periph.pin_in[0xFFA2] = 0   # P5 (analog/digital input)
    cpu = periph.cpu
    for name, (pa, da) in PORTS.items():
        def rd(a, da=da):
            latch = periph.r16(a)
            d = periph.r16(da)
            return (latch & d) | (periph.pin_in.get(a, 0) & ~d & 0xFFFF)
        cpu.read_hooks[pa] = rd


class UMAsic:
    """High-level stand-in for the ME7 monitoring ASIC (UMKOM).

    Init: the firmware uploads a 0x60-word block (loopback passes its checksum).
    Periodic frames: word 1 low byte = question number (bits 7..4) + ASIC
    error count (bits 3..0, kept 0). Questions count down from 0xA to 0, then
    cycle 3..0, changing every 4 frames. A frame is periodic when its word 1
    differs from word 1 of the uploaded block (software independent).

    `sync` (optional, set by a car model that knows the software): a function returning the
    question the ECU expects next. Frame counting drifts when the ECU's 10 ms frames stretch
    under load (50GPHJ at 5000+ rpm: ~11.9 ms frames vs ~46.5 ms checks, a slip every few
    seconds, +3 on the ECU's error counter each time -> reset 0xDD60C). A real module moves on
    when it has the ECU's answer, so it cannot drift; `sync` gives the same behaviour.

    Answer checking (see README "Monitoring ASIC"). Bits 3..0 of word 1 are the question value k:
    the ECU seeds its Level-2 signature with k and answers with an index from a decision tree
    (`answers`, k -> right answer, read from the build by car/umtable.py). The answer to the
    question of one 40 ms group shows up in tx word 1 at the end of the next group; on the q = 0
    group the ECU answers wrong on purpose (16), so the module's error path gets exercised.
    With `answers` set, every answer is graded (report only, nothing the ECU sees changes):
    `report()` gives the counts. Opt-in, all off by default:
      vary_k    send k = 0..15 in turn (default k = 0, as before)
      startup   function -> True while the ECU runs its start-up test (engine stopped, request
                bit set): word 1 then reads 0xFF, as the ECU expects (else 0x300E6C += 3)
      strict    error threshold: +3 per wrong answer, -1 per right one; at `strict` the module
                calls `pins(True)` (the car drives P2.11/P2.12 high) and stays tripped through
                ECU resets. The ECU reads those lines once per boot (50GPHJ 0xDD1F0, first
                frame), so the trip shows at the next reset: SRST 0x12 when FD68.12 is set, else
                SRST 0x1C up to a count in [7724], then fault flags only."""
    sync = None
    answers = None
    vary_k = False
    startup = None
    strict = 0
    pins = None
    def __init__(self):
        self.idx = 0
        self.q = 0xA
        self.frames = 0
        self.active = False
        self.prog_w1 = None
        self.periodic = False
        self.log = []
        self.tripped = getattr(self, 'tripped', False)   # latched until power-off (a new object)
        self.k = 0; self.k_prev = None; self.pending = None; self.err = 0
        self.was_periodic = False; self.rsum = 0
        self.graded = {'right': 0, 'wrong': 0, 'test_right': 0, 'test_wrong': 0, 'by_k': {}, 'startup_ff': 0}

    def select(self, on):
        if on:
            self.idx = 0
            self.active = True
            self.periodic = False
        else:
            if self.active and self.periodic:
                self.frames += 1
                q0 = self.q
                if self.sync is not None and self.q <= 3:
                    self.q = self.sync() & 0x0F
                elif self.frames % 4 == 0:
                    self.q = 3 if self.q == 0 else self.q - 1
                if self.q != q0:                      # a new question group
                    if self.k_prev is not None and q0 <= 3:
                        self.pending = (q0, self.k_prev)
                    self.k_prev = self.k
                    if self.vary_k: self.k = (self.k + 1) & 0x0F
            self.was_periodic = self.active and self.periodic
            self.active = False

    def grade(self, ans):
        q, k = self.pending; self.pending = None
        right = self.answers[k]
        g = self.graded
        if q == 0:                                    # the ECU's deliberate wrong answer
            ok = ans != right; g['test_right' if ok else 'test_wrong'] += 1
        else:
            ok = ans == right; g['right' if ok else 'wrong'] += 1
            r, w = g['by_k'].get(k, (0, 0)); g['by_k'][k] = (r + ok, w + (not ok))
        self.err = max(0, self.err - 1) if ok else self.err + 3
        if self.strict and not self.tripped and self.err >= self.strict:
            self.tripped = True
            if self.pins is not None: self.pins(True)

    def report(self):
        g = self.graded; n = g['right'] + g['wrong']
        return dict(g, rate=(g['right'] / n if n else None), err=self.err, tripped=self.tripped)

    # Opt-in data answers (off by default; the watchdog word 1 is never changed by this).
    # reply(i, tx) -> word or None for words 0 and 2..0x5E of a periodic frame; the module
    # then closes the frame with the checksum the ECU checks (word 0x5F = sum of words
    # 0..0x5E, 50GPHJ 0x64AC0). Without a matching checksum the ECU drops the whole answer.
    reply = None

    def xfer(self, v):
        i = self.idx
        r = self._xfer_wd(v)
        if self.reply is None or not (self.periodic or (i == 0 and self.was_periodic)):
            return r
        if i == 0: self.rsum = 0
        if i == 0x5F:
            return self.rsum & 0xFFFF
        if i != 1:
            x = self.reply(i, v)
            if x is not None: r = x & 0xFFFF
        self.rsum += r
        return r

    def _xfer_wd(self, v):
        i = self.idx
        self.idx += 1
        if i == 1:
            if self.prog_w1 is None:
                self.prog_w1 = v
            elif v != self.prog_w1:
                self.periodic = True
                if self.pending is not None and self.answers is not None:
                    self.grade(v & 0xFF)
                if self.startup is not None and self.startup():
                    self.graded['startup_ff'] += 1
                    return (v & 0xFF00) | 0xFF
                return (v & 0xFF00) | (self.q << 4) | self.k
        return v
