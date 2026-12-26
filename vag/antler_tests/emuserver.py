"""TCP front for the VW / Audi fast emulator (real ME7.5 firmware on the C167 core, K-line bit by bit), so Antler's C++
K-line code (Kline.hpp, through ktest) runs against it. Same protocol as ktest160/simserver.py.
   emuserver.py <flash.bin> <port> [--eeprom e.bin] [--keep] [--irom cpu_rom.bin] [--rp0h 0xE0]   (--keep: flash / EEPROM / RAM carry over between connections)
Emulated time follows the wall clock 1:1 (the core runs ~2.7x real time), so the C++ side's own sleeps, break timing and
P2 / P3 timeouts mean what they do on a car. One connection = one ignition-on (the firmware boots fresh) unless --keep."""
import os, socket, struct, sys, time
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fastcore'), os.path.dirname(os.path.abspath(__file__))]
from emu_kline_fast import FastECU
from me75fast import F
import random


class NoisyECU(FastECU):
    """--glitch P: each ECU byte is spoilt on the wire with probability P (bit 7 lost, as on car 7555 at 52800), seen
    by the cable and by the ECU's own echo check alike. --echo-fail-baud B: at B and above the ECU's own echo always
    comes back wrong (the cable still reads the byte right), as on car 7555 at 124800."""
    glitch = 0.0; echo_fail_baud = 0; rng = random.Random(1)
    def s0tbuf(self, v):
        con, baud = self.s0()
        self.setw(0xFEB0, v)
        if not con & 0x8000: return
        cpb = int(F / baud); b = v & 0xFF
        t0 = max(self.clk(), getattr(self, 'ecu_busy', 0))
        self.ecu_busy = t0 + 10 * cpb
        self.line.add(t0, cpb, b)
        self.request(0xF19C)
        bad = self.rng.random() < self.glitch
        wire = b & 0x7F if bad else b
        echo = wire ^ 0x40 if (self.echo_fail_baud and baud >= self.echo_fail_baud * 0.97) else wire
        def done(wire=wire, echo=echo, baud=baud):
            self.rx.append((self.clk(), wire, baud)); self.log.append(('ecu', round(self.now(), 4), wire))
            self.request(0xFF6C)
            self.uart_in(echo, baud)
        self.at(t0 + 10 * cpb, done)


class WallPort:
    def __init__(self, ecu):
        self.e = ecu; self.baud = 10400; self.bad = 0
        self.w0 = time.perf_counter(); self.v0 = ecu.now()
        self.lag = 0.0

    def sync(self):
        target = self.v0 + (time.perf_counter() - self.w0)
        if self.e.now() < target:
            self.e.run_until(target)
        self.lag = max(self.lag, time.perf_counter() - self.w0 - (self.e.now() - self.v0))

    def _pop(self):
        _, b, baud = self.e.rx.popleft()
        if abs(baud - self.baud) / self.baud > 0.04:
            # A UART at another speed still sees something: a much faster byte is one short low pulse, read as FF
            # (car 7555: the ECU's 07 at 124800 came in as FF at 10400); a much slower one as 00 (or nothing).
            self.bad += 1
            return 0xFF if baud > 2 * self.baud else (0x00 if baud * 2 < self.baud else None)
        return b

    def configure(self, baud): self.sync(); self.baud = baud
    def write(self, data): self.sync(); self.e.tester_send(bytes(data), self.baud)
    def set_break(self, on): self.sync(); self.e.line.brk = on
    def purge(self): self.sync(); self.e.rx.clear()
    def in_waiting(self): self.sync(); return len(self.e.rx)

    def read(self, n, timeout):
        end = time.perf_counter() + timeout; out = bytearray()
        while True:
            self.sync()
            while self.e.rx and len(out) < n:
                b = self._pop()
                if b is not None: out.append(b)
            if out or time.perf_counter() >= end:
                return bytes(out)
            time.sleep(0.0003)


def main():
    flash = open(sys.argv[1], 'rb').read()
    port_no = int(sys.argv[2])
    eeprom = None
    if '--eeprom' in sys.argv: eeprom = open(sys.argv[sys.argv.index('--eeprom') + 1], 'rb').read()
    keep = '--keep' in sys.argv
    kw = {}
    if '--irom' in sys.argv: kw['irom'] = open(sys.argv[sys.argv.index('--irom') + 1], 'rb').read()   # car's CPU ROM
    if '--rp0h' in sys.argv: kw['rp0h'] = int(sys.argv[sys.argv.index('--rp0h') + 1], 0)
    if '--glitch' in sys.argv: NoisyECU.glitch = float(sys.argv[sys.argv.index('--glitch') + 1])
    if '--echo-fail-baud' in sys.argv: NoisyECU.echo_fail_baud = int(sys.argv[sys.argv.index('--echo-fail-baud') + 1])
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port_no)); srv.listen(1)
    print('ready', flush=True)
    ecu = None
    while True:
        c, _ = srv.accept()
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if ecu is None or not keep:
            ecu = NoisyECU(flash, eeprom, **kw)
        p = WallPort(ecu)
        def need(k):
            b = b''
            while len(b) < k:
                d = c.recv(k - len(b))
                if not d: raise EOFError
                b += d
            return b
        try:
            while True:
                op = need(1)
                if op == b'W':
                    k, = struct.unpack('<H', need(2)); p.write(need(k))
                elif op == b'R':
                    k, ms = struct.unpack('<HI', need(6)); d = p.read(k, ms / 1000.0)
                    c.sendall(struct.pack('<H', len(d)) + d)
                elif op == b'B': p.set_break(need(1) != b'\0')
                elif op == b'C': p.configure(struct.unpack('<I', need(4))[0])
                elif op == b'P': p.purge()
                elif op == b'I': c.sendall(struct.pack('<H', p.in_waiting()))
                elif op == b'Q':                      # status: where the CPU is and how ASC0 is set up
                    p.sync(); ips = []
                    for _ in range(12):
                        ecu.run_until(ecu.now() + 0.0007); ips.append(ecu.L.cpu_get_ip(ecu.h))
                    con, real = ecu.s0()
                    txt = ('t=%.1fs IP samples %s S0CON=%04X S0BG=%d baud=%.0f P3=%04X DP3=%04X srst=%s E228=%s' %
                           (ecu.now(), ' '.join('%06X' % x for x in ips), con, ecu.w(0xFEB4), real, ecu.w(0xFFC4), ecu.w(0xFFC6),
                            ecu.srst(), bytes(ecu.e.cpu.iram[0xE228:0xE22C]).hex())).encode()
                    c.sendall(struct.pack('<H', len(txt)) + txt)
        except (EOFError, ConnectionError):
            pass
        c.close()
        print('session: %.1f s emulated, worst lag behind wall %.3f s, bytes at wrong baud %d, srst %s' %
              (ecu.now(), p.lag, p.bad, ecu.srst()), flush=True)
        if keep:
            open('/tmp/emu_flash_after.bin', 'wb').write(bytes(ecu.e.cpu._flash.raw))
            open('/tmp/emu_eeprom_after.bin', 'wb').write(bytes(ecu.e.eeprom.mem))


main()
