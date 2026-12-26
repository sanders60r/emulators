"""Audi ME7.5 (360101, 24 MHz) on the shared fast C167 core.
Adds what the Volvo set-up does not have: the ME7.5 memory map (flash 0x800000, RAM 0x380000-0x387FFF),
KL15 on P4.4, the 24 MHz strap (RP0H), and the monitoring-module (UM) reply pulse on P2.5 / CC5 (UMKOM).
UM model = the one in tests/fw_explore.py: after the FR releases P2.5 it answers with a mid-class pulse, cycling the
class (16 classes, T1 ticks at 1.5 MHz). It does not judge the FR's answer (a real UM does)."""
import ctypes, os, sys, heapq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fastemu

F = 24_000_000
BOUNDS = [0x1872, 0x19EB, 0x1B6E, 0x1D06, 0x1EAF, 0x2067, 0x2234, 0x2410, 0x2601, 0x2806, 0x2A1E, 0x2C4F,
          0x2E97, 0x30F8, 0x336D, 0x3601, 0x38AE]


class ME75:
    def __init__(self, flash, eeprom=None, spi=3, strict=15, kl15=True, um=True):
        L = fastemu._load()
        L.cpu_set_map.argtypes = [ctypes.c_uint32] * 3
        for n, a in (('cpu_set_strict', [ctypes.c_void_p, ctypes.c_int]),
                     ('cpu_pin_edge', [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint32])):
            getattr(L, n).argtypes = a
        L.cpu_set_map(0x800000, 0x380000, 0x8000)
        L.cpu_set_dev.argtypes = [ctypes.c_uint32] * 2; L.cpu_dev.restype = ctypes.POINTER(ctypes.c_uint8)
        L.cpu_set_dev(0x480000, 0x1000)
        L.cpu_set_seg0_plain.argtypes = [ctypes.c_int]
        L.cpu_set_seg0_plain(1)                       # ASSUMPTION, see c167core.c g_seg0_plain (same as the Python model)
        L.cpu_set_xram.argtypes = [ctypes.c_uint32] * 2
        L.cpu_set_xram(0xC000, 0xE000)                # C167CS 6 KB XRAM window, live when the firmware enables it (XPERCON.11 + XPEN)               # CS2 = CC650 (8-bit device); regs 0x58/0x59 read A0 EF on the car
        d = L.cpu_dev(); d[0x58], d[0x59] = 0xA0, 0xEF
        self.L = L
        self.e = e = fastemu.make(flash, eeprom, allow_python=False, ee_addr_bytes=1, ee_size=512)   # 95040 on the 360101 (checked against the car EEPROM)
        self.h = e.cpu.h
        L.cpu_set_spi(self.h, spi); L.cpu_set_strict(self.h, strict)
        self.spi = spi
        e.set_ignore_srst(True)
        e.cpu.iram[0xF024], e.cpu.iram[0xF025] = 0x01, 0x04    # XPERCON reset value 0401h: CAN1 + 2 KB XRAM (UM table 9-9)
        e.cpu.iram[0xF108] = 0xE0                     # RP0H strap: 24 MHz part (firmware picks its baud constants from it)
        e.cpu.extram[0x47FC] = e.cpu.extram[0x47FD] = 0xFF   # RAM checksum mismatch -> cold start, as at a real power-on
        if kl15: e.pin_in('P4', e.pin_in('P4') | 1 << 4)
        L.cpu_set_adc.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32]
        for ch in range(16): L.cpu_set_adc(self.h, ch, 512)    # 2.5 V everywhere, as tests/fw_explore.py
        L.cpu_set_adc(self.h, 5, int(3.9 / 5 * 1023))           # ch 5 = battery: WUB ~13.9 V (0.0704 V/bit)
        e.pin_in('P2', e.pin_in('P2') | 1 << 5)        # UM line idles high
        self.ev = []; self.um = um; self.dp25 = 0; self.n = 0; self.sent = []
        self._poll = 0

    def now(self): return self.e.states / F
    def clk(self): return self.e.states

    def at(self, clk, fn): heapq.heappush(self.ev, (clk, id(fn), fn))

    def _um_poll(self):
        dp = (self.e.cpu.iram[0xFFC2] >> 5) & 1
        if self.um and self.dp25 and not dp:            # FR released P2.5
            k = (self.n * 7 + 3) % 16; self.n += 1
            w = (BOUNDS[k] + BOUNDS[k + 1]) // 2 * 16
            t0 = self.clk() + 9 * 24_000
            self.at(t0, lambda: self._edge(0)); self.at(t0 + w, lambda: self._edge(1))
            self.sent.append(k)
        self.dp25 = dp

    def _edge(self, level):
        self.L.cpu_pin_edge(self.h, 0, 1 << 5, level, 1 << 5)   # P2.5, CC5

    def run_until(self, t):
        end = int(t * F); poll = F // int(__import__("os").environ.get("EMU_POLL_HZ", "4000"))   # UM line checked every 0.25 ms (EMU_POLL_HZ: finer, for byte timing)
        while self.clk() < end:
            nxt = min(end, self._poll + poll, self.ev[0][0] if self.ev else end)
            n = max(8, (nxt - self.clk()) // self.spi)
            self.e.run(n)
            if self.clk() >= self._poll + poll:
                self._poll = self.clk(); self._um_poll()
            while self.ev and self.ev[0][0] <= self.clk():
                heapq.heappop(self.ev)[2]()

    def ram(self): return bytes(self.e.cpu.extram[:0x8000])
    def srst(self): return self.e.srst_log()
