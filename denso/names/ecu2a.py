"""ecu.py's Ecu for the 2 MB SH72543R builds (13A200, 3E10, 13T300): boot the image on the SH-2A core
(denso/dcar2a.py, sh7254.py) and talk ISO-TP to it on 7E0 / 7DF -> 7E8, with the same methods
(run_ms, drain, ram, put, ask) so the DID scan and the sentinel test run unchanged.

RAM is 0xFFF80000-0xFFF9FFFF here; STKS are the stack ranges the application uses (from r15 seen
while it runs, see stack_range), is_var a RAM address outside them."""
import sys, struct
sys.path.insert(0, 'D:/Foundation/emulators/denso')
import dcar2a, sh7254

IMG = {'a2': r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/SI6T_13A200_030_Y283_352_US_PS/Randy Stage 3 Tune FLASH.bin',
       'e3': r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/V_E6T30_70_3E10/3.0_t6_ori.bin',
       't3': r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/SI6T_13T300_Y283_352_EU_350H/Copy of V60_Polestar_ori.bin'}
RAM = (sh7254.RAM0, sh7254.RAM1)
# the stacks (r15 sampled every 0.1 ms on the 13A200: FFF87Fxx during start-up, FFF9C7xx-FFF9E890
# while the tasks run; main's sp is FFF9E890, the OS words above it are data)
STKS = ((0xFFF87C00, 0xFFF88000), (0xFFF9C000, 0xFFF9E8A0))
STK = STKS[1]


def is_stack(a): return any(lo <= a < hi for lo, hi in STKS)
def is_var(a): return RAM[0] <= a < RAM[1] and not is_stack(a)


class Ecu:
    def __init__(self, which, extra=(), func=False, plant=False):
        self.car = dcar2a.DensoCar2A(IMG[which], list(extra), log=lambda s: None)
        self.plant = None
        if plant:                              # exhaust sensors of a running engine (denso/afsensor.py)
            import afsensor, spiic             # and the RSPI B IC whose multiplexer reads them back
            self.spiic = spiic.attach(self.car)
            self.plant = afsensor.attach(self.car)
        self.cpu = self.car.cpu
        self.req = 0x7DF if func else 0x7E0; self.phys = 0x7E0; self.rsp = {0x7E8}
        self.flash = self.car.f

    def run_ms(self, ms):
        self.car.chip.run(max(1, int(ms * dcar2a.CPU_HZ / 1000)))

    def drain(self):
        r = self.car.chip.bus.rcan; out = []
        for ch in range(2):
            out += [f for f in r.tx[ch] if f[0] in self.rsp]; r.tx[ch].clear()
        return out

    def ram(self, a, n=4):
        return self.car.ram(a, n)

    def put(self, a, n, v, flt=False):
        b = struct.pack('>f', v) if flt else (int(v) & ((1 << 8 * n) - 1)).to_bytes(n, 'big')
        o = a - RAM[0]; self.car.chip.bus.ram[o:o + n] = b

    def _send(self, ident, data):
        self.car.chip.bus.rcan.rx[0].append((ident, 0, bytes(data).ljust(8, b'\0')))

    def ask(self, t, phys=False, step=1, hold=()):
        for h in hold: self.put(*h)
        t = bytes(t); dst = self.phys if phys else self.req
        if len(t) <= 7:
            self._send(dst, bytes([len(t)]) + t)
        else:                                   # ISO-TP: first frame, wait for the flow control, then the rest
            self._send(dst, bytes([0x10 | (len(t) >> 8), len(t) & 0xFF]) + t[:6])
            fc = None
            for _ in range(200):
                self.run_ms(0.5)
                fc = next((f[2] for f in self.drain() if f[2][:1] and f[2][0] >> 4 == 3), None)
                if fc: break
            else: return None
            st = fc[2] if fc[2] <= 0x7F else 1            # STmin, ms (the 2 MB ECU asks for 10 ms)
            rest = t[6:]; sn = 1
            while rest:
                self._send(dst, bytes([0x20 | (sn & 15)]) + rest[:7]); rest = rest[7:]; sn += 1
                self.run_ms(max(st, 0.05))
        total = None; data = b''
        for _ in range(int(300 / step)):
            if hold:                       # every 0.01 ms: a task that rewrites the value just before the
                for _ in range(int(step * 100)):   # handler reads it would hide the held value at 0.1 ms
                    self.run_ms(0.01)
                    for h in hold: self.put(*h)
            else: self.run_ms(step)
            for f in self.drain():
                d = f[2]
                if not d: continue
                k = d[0] >> 4
                if k == 0:
                    data = d[1:1 + (d[0] & 15)]
                    if not (len(data) >= 3 and data[0] == 0x7F and data[2] == 0x78): total = len(data)
                elif k == 1:
                    total = ((d[0] & 15) << 8) | d[1]; data = d[2:]
                    self._send(self.phys, bytes.fromhex('3000000000000000'))
                elif k == 2: data += d[1:]
            if total is not None and len(data) >= total: return data[:total]
        return None


def stack_range(which, ms=3000):
    """lowest and highest r15 seen while the application runs (sampled every 0.1 ms)"""
    e = Ecu(which); lo, hi = 1 << 32, 0
    for _ in range(ms * 10):
        e.run_ms(0.1); sp = e.cpu.r[15]
        if RAM[0] <= sp <= RAM[1]: lo = min(lo, sp); hi = max(hi, sp)
    return lo, hi


if __name__ == '__main__':
    print('%08X-%08X' % stack_range(sys.argv[1]))
