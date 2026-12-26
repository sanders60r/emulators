"""K-line (ASC0) on the fast C167 core: the me7suite client talks to real 360101 firmware at ~20 M instructions/s.
Same interface as tools/tests/emu_kline.py EmuECU (client(), me7(), now(), run_until(), line, rx), so the same tests run.

ASC0 (C167CS UM ch.11): S0CON FFB0, S0BG FEB4, S0TBUF FEB0, S0RBUF FEB2, S0TIC FF6C, S0RIC FF6E, S0EIC FF70, S0TBIC F19C.
Baud = fCPU / (16 * (2 + BRS) * (S0BG + 1)). One wire: TXD0 (P3.10) and RXD0 (P3.11) through the transceiver, so the ECU
hears its own bytes and the tester sees its echo (dumb KKL cable). The wire level is followed bit by bit for both senders
and the tester's break; P3.11 is driven from it at every bit edge, so the firmware's 5-baud polling sees the real waveform.
A byte reaches a UART only when the baud is within 4 %."""
import collections, ctypes, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from me75fast import ME75, F

P3 = 1          # port index in the C core (P2 = 0, P3 = 1, P4 = 2 ...)


class Line:
    """level of the K-line wire as a function of emulated time"""
    def __init__(self, ecu):
        self.ecu, self.frames, self._brk = ecu, [], False

    @property
    def brk(self): return self._brk

    @brk.setter
    def brk(self, v):
        self._brk = bool(v); self.ecu._pin()

    def add(self, t0, cpb, b):
        self.frames.append((t0, cpb, b)); self.frames = self.frames[-64:]
        for k in range(11):
            self.ecu.at(t0 + k * cpb, self.ecu._pin)

    def level(self, t):
        if self._brk: return 0
        for t0, cpb, b in reversed(self.frames):
            k = (t - t0) // cpb
            if 0 <= k < 10:
                return 0 if k == 0 else (1 if k == 9 else (b >> (k - 1)) & 1)
        return 1


class _Mem:
    """ecu.e.m[...] like the Python core's flat memory: flash 0x800000+, RAM 0x380000-0x387FFF, IRAM/SFR 0xE000-0xFFFF"""
    def __init__(self, ecu): self.ecu = ecu
    def _region(self, a):
        c = self.ecu.e.cpu
        if 0x800000 <= a < 0x800000 + len(c._flash.raw): return c._flash, a - 0x800000
        if 0x380000 <= a < 0x388000: return c.extram, a - 0x380000
        if 0xE000 <= a < 0x10000: return c.iram, a
        raise IndexError(f'address {a:06X} not mapped in this view')
    def __getitem__(self, k):
        if isinstance(k, slice):
            buf, o = self._region(k.start); n = k.stop - k.start
            return buf.raw[o:o + n] if buf is self.ecu.e.cpu._flash else bytes(buf[o:o + n])
        buf, o = self._region(k)
        return buf.raw[o] if buf is self.ecu.e.cpu._flash else buf[o]
    def __setitem__(self, k, v):
        if isinstance(k, slice):
            for i, b in enumerate(v): self[k.start + i] = b
            return
        buf, o = self._region(k)
        if buf is self.ecu.e.cpu._flash: buf[o] = bytes([v])
        else: buf[o] = v


class _Pins(dict):
    """ecu.x.ext[port] = external pin levels, as in tests/fw_explore.py (0xFFC8 = P4: bit 4 = terminal 15)"""
    IDX = {0xFFC0: 0, 0xFFC4: 1, 0xFFC8: 2, 0xFFCC: 3, 0xFFD0: 4, 0xFFD4: 5}
    def __init__(self, ecu): super().__init__(); self.ecu = ecu
    def __getitem__(self, port): return self.ecu.L.cpu_get_pin_in(self.ecu.h, self.IDX[port])
    def __setitem__(self, port, v): self.ecu.L.cpu_set_pin_in(self.ecu.h, self.IDX[port], v & 0xFFFF)


class FastECU(ME75):
    def __init__(self, flash, eeprom=None, boot_ms=400, kl15=True, chip=True, irom=None, rp0h=None, cs2=None, **kw):
        if eeprom is None:                                            # same default image as the Python-core emulator
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tests'))
            from fw360101 import image
            eeprom = bytes(image())
        super().__init__(flash, eeprom, kl15=kl15, **kw)
        L, e = self.L, self.e
        for n, a, r in (('cpu_set_pin_in', [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32], None),
                        ('cpu_get_pin_in', [ctypes.c_void_p, ctypes.c_int], ctypes.c_uint32),
                        ('cpu_flash_cmds', [ctypes.c_void_p, ctypes.c_int, ctypes.c_int], None)):
            f = getattr(L, n); f.argtypes = a; f.restype = r
        if chip: L.cpu_flash_cmds(self.h, 1, 0x2258)          # Am29F800BB command machine on the flash
        if irom is not None:                                          # the car's internal ROM (Antler Read CPU ROM): ROMEN = 1
            L.cpu_set_irom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            L.cpu_set_irom(self.h, bytes(irom), 1)
        if rp0h is None and irom is not None: rp0h = 0xC1              # the car's strap (CarDay11 SFR read); RP0H.5 = 0 for the IROM
        if rp0h is not None: e.cpu.iram[0xF108] = rp0h                # clock / config strap (me75fast sets 0xE0)
        # CS2 device at 0x480000 (8-bit, 256-byte register window repeated through 4 KB). Default: the car's key-on
        # registers (CarDay11 cs2_a.bin), so ambient pressure, brake booster, battery via relay, the pedal and cruise
        # switches read as on the car. cs2='none' keeps me75fast's two preset bytes.
        if cs2 is None:
            fn = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cs2_360101_keyon.bin')
            cs2 = open(fn, 'rb').read() if os.path.exists(fn) else 'none'
        if cs2 != 'none':
            d = L.cpu_dev(); self.cs2 = bytearray(cs2[:256])
            for k in range(4096): d[k] = self.cs2[k & 0xFF]
        self.line = Line(self); self.rx = collections.deque(); self.log = []
        from types import SimpleNamespace
        e.m = _Mem(self)                                              # compatibility with tests written for the Python core
        self.x = SimpleNamespace(spi=SimpleNamespace(d=e.eeprom.mem), ext=_Pins(self))
        self.ir = e.cpu.iram
        e.cpu.write_hooks[0xFEB0] = lambda a, v, mask: self.s0tbuf(v)
        self._pin()
        self.run_until(boot_ms / 1000)

    @property
    def sys(self):
        """compatibility: ecu.sys.counts[vector] = interrupts taken (like tests/c167sys.py)"""
        from types import SimpleNamespace
        self.L.cpu_int_stats.restype = ctypes.POINTER(ctypes.c_uint32)
        st = self.L.cpu_int_stats(self.h)
        return SimpleNamespace(counts={v: st[v] for v in range(128) if st[v]}, clk=self.clk())

    # ---------- CS2 inputs (map found 1 Dec 2026 by changing one register at a time; register: what the firmware makes of it)
    CS2_REGS = {0x08: 'wubr (battery via main relay)', 0x0C: 'pbkv (brake booster pressure)', 0x0E: 'cruise off-tip switch (S_fgrat)',
                0x12: 'cruise main switch (S_fgrhs)', 0x16: 'pu (ambient pressure sensor)', 0x1A: 'idle-target input (nsol)',
                0x1E: 'temperature before throttle (ftvdk)', 0x42: 'switch byte', 0x48: 'B_ldpi'}
    def cs2_set(self, reg, value):
        """write one CS2 register (all 16 mirrors)"""
        d = self.L.cpu_dev()
        for rep in range(16): d[rep * 0x100 + reg] = value & 0xFF
        if hasattr(self, 'cs2'): self.cs2[reg] = value & 0xFF
    def _cs2_bit(self, bit, on):
        v = self.L.cpu_dev()[0x42]; self.cs2_set(0x42, v | (1 << bit) if on else v & ~(1 << bit))
    def brake(self, pressed=True): self._cs2_bit(3, not pressed)       # 0x42 bit 3, active low (B_br)
    def clutch(self, pressed=True): self._cs2_bit(6, not pressed)      # 0x42 bit 6, active low (B_kuppl)
    def cruise_set(self, pressed=True): self._cs2_bit(5, pressed)      # 0x42 bit 5 (S_fgrsv)
    def cruise_resume(self, pressed=True): self._cs2_bit(4, pressed)   # 0x42 bit 4 (S_fgrwb)

    # ---------- small helpers on the core's SFR space
    def w(self, a): return self.ir[a] | self.ir[a + 1] << 8
    def setw(self, a, v): self.ir[a] = v & 0xFF; self.ir[a + 1] = (v >> 8) & 0xFF
    def request(self, ic): self.ir[ic] |= 0x80                       # hardware sets xxIR
    def _pin(self):
        v = self.L.cpu_get_pin_in(self.h, P3)
        lvl = self.line.level(self.clk())
        self.L.cpu_set_pin_in(self.h, P3, v & ~0x0800 | lvl << 11)

    # ---------- ASC0
    def s0(self):
        con, bg = self.w(0xFFB0), self.w(0xFEB4)
        return con, F / (16 * (2 + (con >> 13 & 1)) * (bg + 1))

    def s0tbuf(self, v):
        con, baud = self.s0()
        self.setw(0xFEB0, v)
        if not con & 0x8000: return
        cpb = int(F / baud); b = v & 0xFF
        t0 = max(self.clk(), getattr(self, 'ecu_busy', 0))
        self.ecu_busy = t0 + 10 * cpb
        self.line.add(t0, cpb, b)
        self.request(0xF19C)                                         # transmit buffer free at once
        def done(b=b, baud=baud):
            self.rx.append((self.clk(), b, baud)); self.log.append(('ecu', round(self.now(), 4), b))
            self.request(0xFF6C)                                     # S0TIR: frame sent
            self.uart_in(b, baud)                                    # own echo through the transceiver
        self.at(t0 + 10 * cpb, done)

    def uart_in(self, b, baud):
        con, ecu_baud = self.s0()
        if not (con & 0x8000 and con & 0x10): return
        if abs(ecu_baud - baud) / baud > 0.04:
            if con & 0x40: self.setw(0xFFB0, con | 0x200); self.request(0xFF70)    # framing error
            return
        if self.ir[0xFF6E] & 0x80 and con & 0x80:
            self.setw(0xFFB0, con | 0x400); self.request(0xFF70)                    # overrun
        self.setw(0xFEB2, b); self.request(0xFF6E)

    # ---------- tester side
    def tester_send(self, data, baud):
        cpb = int(F / baud)
        for b in data:
            t0 = max(self.clk(), getattr(self, 'tester_busy', 0)); self.tester_busy = t0 + 10 * cpb
            self.line.add(t0, cpb, b); self.log.append(('tester', round(t0 / F, 4), b))
            def done(b=b):
                self.rx.append((self.clk(), b, baud))                 # dumb-cable echo
                self.uart_in(b, baud)
            self.at(t0 + 10 * cpb, done)

    def patch_clock(self):
        from me7suite import kwp2000, serialport, me7
        clock = VirtualTime(self)
        kwp2000.time = clock; me7.time = clock
        serialport.busy_wait_until = clock.busy_wait_until; kwp2000.busy_wait_until = clock.busy_wait_until
        kwp2000.KWP._start_tester_present = lambda self_: None

    def client(self, log=print):
        from me7suite import kwp2000
        self.patch_clock(); return kwp2000.KWP(EmuPort(self), log=log)

    def me7(self, log=print, fast_baud=124800):
        from me7suite import me7
        self.patch_clock(); return me7.ME7(EmuPort(self), log=log, fast_baud=fast_baud)


class VirtualTime:
    def __init__(self, ecu): self.ecu = ecu
    def perf_counter(self): return self.ecu.now()
    def time(self): return 1_800_000_000 + self.ecu.now()
    def monotonic(self): return self.ecu.now()
    def sleep(self, dt): self.ecu.run_until(self.ecu.now() + max(dt, 0))
    def busy_wait_until(self, t): self.ecu.run_until(t)


class EmuPort:
    """serialport.py interface on the emulated K-line (bytes more than 4 % off the tester's baud are dropped -> `bad`)"""
    def __init__(self, ecu): self.ecu = ecu; self.baud = 10400; self.bad = 0
    def _pop(self):
        _, b, baud = self.ecu.rx.popleft()
        if abs(baud - self.baud) / self.baud > 0.04: self.bad += 1; return None
        return b
    def configure(self, baud, parity='N', stopbits=1, bits=8): self.baud = baud
    def write(self, data): self.ecu.tester_send(bytes(data), self.baud); return len(data)
    def _read(self, n, timeout, first_only):
        e = self.ecu; end = e.now() + timeout; out = bytearray()
        while len(out) < n:
            while e.rx and len(out) < n:
                b = self._pop()
                if b is not None: out.append(b)
            if len(out) >= n or e.now() >= end or (first_only and out): break
            e.run_until(min(end, e.now() + 0.0005))
        return bytes(out)
    def read(self, n, timeout): return self._read(n, timeout, True)
    def read_exact(self, n, timeout): return self._read(n, timeout, False)
    def purge(self):
        e = self.ecu; e.run_until(max(e.now(), getattr(e, 'tester_busy', 0) / F)); e.rx.clear()
    def drain(self, timeout=0.5): self.ecu.run_until(max(self.ecu.now(), getattr(self.ecu, 'tester_busy', 0) / F))
    def in_waiting(self): return len(self.ecu.rx)
    def set_break(self, on): self.ecu.line.brk = on
    def set_dtr(self, on): pass
    def set_rts(self, on): pass
    def close(self): pass
