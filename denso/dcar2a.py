"""A 2 MB Denso SH72543R ECU (13A200, 3E10, 13T300) behind the virtual J2534 cable
(vj2534/server.py --ecu denso picks this for a 2 MB image).

The same face as dcar.DensoCar: e.states / e.clock_hz(), bus.send / bus.tx / bus.step, step(chunk,
hook, sub), run(n), quiet, real_resets and ram(a, n). The CPU is sh2acore.dll (SH-2A), the
peripherals are sh7254.py (Python).

CAN: RCAN-TL1 channel A is the diagnostic bus (it holds the 7E8 transmit mailbox); frames from the
cable go to channel A only and only channel A's frames come back. Channel B's frames are counted
and dropped (bus.sent[1]).

Board: key on (PG8 = 1, the ignition input the ECU reads through its port table), engine off,
every other pin low, analog inputs as --an gives them (12-bit counts or volts with a V suffix,
5 V full scale), default 0. Untested on a real car.
"""
import os, sys, collections

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import sh7254, periph

CPU_HZ = sh7254.ICLK
TAP_ID = {0x18DA10F1: 0x7E0, 0x18DB33F1: 0x7DF, 0x18DAF110: 0x7E8}
DEFAULT_PINS = {'PG8': 1}                           # ignition (KL15) on


def program_of(img):
    """the build name in the application header (F194 as the ECU gives it, e.g. SI6T_13T300_Y283_352_EU_350H)"""
    import re
    m = re.search(rb'((?:SI6T_)?(?:[0-9]{2}[A-Z][0-9]{3}|[0-9A-Z]{2}[0-9]{2})_[0-9A-Z]{3,4}_[0-9A-Z]{3,4}_[0-9A-Z_]+)', img)
    return m.group(1).decode().rstrip('_') if m else None


def parse_board(argv):
    """--pin PG8=1, --an AN5=2.5V / AN5=2048, --pin-at PA13=1@1500000 (instruction count)"""
    pins = dict(DEFAULT_PINS); analog = {}; timed = []
    it = iter(argv)
    for k in it:
        if k == '--pin':
            p, v = next(it).split('='); pins[p] = int(v)
        elif k == '--an':
            p, v = next(it).split('='); n = int(p.upper().lstrip('AN'))
            analog[n] = int(round(float(v[:-1]) / 5.0 * 4095)) if v.upper().endswith('V') else int(v, 0)
        elif k == '--pin-at':
            p, rest = next(it).split('='); v, t = rest.split('@'); timed.append((int(t), p, int(v)))
    return periph.Board(pins=pins, analog=analog, timed=timed)


class _E:
    def __init__(self, cpu):
        self.cpu = cpu
        cpu.__dict__['code_phys'] = lambda: cpu.pc
        cpu.__dict__['phys_read16'] = lambda a: 0

    @property
    def states(self):
        return self.cpu.icount

    def clock_hz(self):
        return CPU_HZ


class _Bus:
    def __init__(self, chip, tap=None):
        self.chip = chip; self.tx = []; self.log_tx = True; self.dropped = 0; self.sent = [0, 0]; self.tap = tap

    def send(self, ident, data, ext):
        if self.tap: self.tap.host(TAP_ID.get(ident, ident), bytes(data))
        r = self.chip.bus.rcan
        if r.mcr[0] & 1: self.dropped += 1; return            # channel A in reset: not on the bus
        r.rx[0].append((ident, 1 if ext else 0, bytes(data)[:8]))

    def step(self):
        self.collect()

    def collect(self):
        r = self.chip.bus.rcan; t = self.chip.cpu.icount
        for f in r.tx[0]:
            self.sent[0] += 1
            self.tx.append((t, f[0], f[2]))
            if self.tap: self.tap.ecu(t / CPU_HZ, TAP_ID.get(f[0], f[0]), f[2])
        self.sent[1] += len(r.tx[1])
        r.tx[0].clear(); r.tx[1].clear()


class DensoCar2A:
    quiet = False

    def __init__(self, path, argv=(), log=print, tap=None, eeprom=None):
        self.path = path; self.log = log
        self.f = open(path, 'rb').read()
        self.program = program_of(self.f) or os.path.basename(path)
        self.board = parse_board(list(argv))
        self.chip = sh7254.Chip(self.f, board=self.board, eeprom=eeprom)
        self.cpu = self.chip.cpu
        self.tap = _tap_class()(tap, self.ram) if tap else None
        self.e = _E(self.cpu); self.bus = _Bus(self.chip, self.tap)
        self._errs = 0; self._ms = 0

    def _run(self, n):
        if self.tap:
            end = self.cpu.icount + int(n); ms_insns = CPU_HZ // 1000
            while self.cpu.icount < end:
                self.chip.run(min(end - self.cpu.icount, ms_insns - self.cpu.icount % ms_insns))
                ms = self.cpu.icount // ms_insns
                if ms != self._ms: self._ms = ms; self.tap.tick()
        else:
            self.chip.run(int(n))
        if len(self.cpu.cb_errors) > self._errs:
            for e in self.cpu.cb_errors[self._errs:self._errs + 3]: self.log('emulator callback error: %r' % (e,))
            self._errs = len(self.cpu.cb_errors)

    def run(self, n):
        self._run(n); self.bus.collect()

    def step(self, chunk=20000, hook=None, sub=None):
        if sub:
            for _ in range(chunk // sub[0]):
                self._run(sub[0]); sub[1]()
        else:
            self._run(chunk)

    def real_resets(self, on=True):
        pass

    def ram(self, a, n):
        """n bytes of on-chip RAM (0xFFF80000-0xFFF9FFFF) as the ECU has them"""
        if sh7254.RAM0 <= a and a + n <= sh7254.RAM1:
            return bytes(self.chip.bus.ram[a - sh7254.RAM0:a - sh7254.RAM0 + n])
        return bytes(n)

    def status(self):
        r = self.chip.bus.rcan
        return 'RCAN A %s, RCAN B %s' % ('running' if not r.mcr[0] & 1 else 'in reset',
                                        'running' if not r.mcr[1] & 1 else 'in reset')


def _tap_class():
    import dcar
    return dcar._tap_class()
