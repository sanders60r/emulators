"""A Denso SH7058 ECU (BH10, 1E10, ...) behind the virtual J2534 cable (vj2534/server.py --ecu denso).

DensoCar gives vj2534.server.Device what it uses of the ME7 and ME9 cars: e.states / e.clock_hz()
(the CPU's instruction count and 80 MHz), bus.send / bus.tx / bus.step (CAN frames to and from the
HCAN-II model in C), step(chunk, hook, sub), quiet and real_resets.

Both HCAN channels sit on the one cable bus: a frame from the cable goes to each channel that is
out of reset (1E10 receives 7E0 on HCAN1 and answers 7E8 from HCAN0; BH10 uses HCAN0 alone with
29-bit 18DA10F1 / 18DAF110), and frames from both channels come back to the cable. A frame one
channel sends is not looped to the other.

The CPU, the peripherals and interrupts run in C (sh2core.dll, sh7058hw.c); the board is the one
sh7058.parse_board builds from --pin / --an / --pin-at. No engine model: key on, engine off, the
analog inputs as given (default: what sh7058.Board sets).
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import sh7058, sh2fast, periph

CPU_HZ = periph.ICLK
# the tap (me9/vcar.py Tap) follows UDS on 0x7E0 / 0x7DF -> 0x7E8: BH10's 29-bit ids are given to it as those
TAP_ID = {0x18DA10F1: 0x7E0, 0x18DB33F1: 0x7DF, 0x18DAF110: 0x7E8}


def program_of(img):
    """a short name for the program in the image: the Denso software part (e.g. BH10 ...) if found"""
    import re
    m = re.search(rb'([0-9A-Z]{4}_[0-9]{3}_[0-9]{2}w[0-9]{2}[0-9A-Z_]*)', img)
    return m.group(1).decode().rstrip('_') if m else None


def _tap_class():
    """me9/vcar.py's Tap class alone: importing vcar would load the ME9 modules, and its
    periph is not this folder's periph."""
    import ast
    src = open(os.path.join(os.path.dirname(HERE), 'me9', 'vcar.py'), encoding='utf-8').read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == 'Tap')
    ns = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'me9/vcar.py', 'exec'), ns)
    return ns['Tap']


class _E:
    def __init__(self, cpu):
        self.cpu = cpu
        cpu.code_phys = lambda: cpu.pc
        cpu.phys_read16 = lambda a: 0          # the ME7 CAN bit-timing read; Device's rate is set apart

    @property
    def states(self):
        return self.cpu.icount

    def clock_hz(self):
        return CPU_HZ


class _Bus:
    def __init__(self, cpu, tap=None):
        self.cpu = cpu; self.tx = []; self.log_tx = True; self.dropped = 0; self.sent = [0, 0]; self.tap = tap

    def send(self, ident, data, ext):
        if self.tap: self.tap.host(TAP_ID.get(ident, ident), bytes(data))
        hw = self.cpu.hw; hit = False
        for ch in range(2):
            if hw.mcr[ch] & 1: continue                      # channel in reset: not on the bus
            hit |= self.cpu.can_push(ch, ident, ext, bytes(data)[:8])
        if not hit: self.dropped += 1

    def step(self):
        self.collect()

    def collect(self):
        t = self.cpu.icount
        for ch in range(2):
            while True:
                f = self.cpu.can_pop(ch)
                if f is None: break
                self.sent[ch] += 1
                self.tx.append((t, f[0], f[2]))
                if self.tap: self.tap.ecu(t / CPU_HZ, TAP_ID.get(f[0], f[0]), f[2])


class DensoCar:
    quiet = False

    def __init__(self, path, argv=(), log=print, tap=None):
        self.path = path; self.log = log
        self.f = open(path, 'rb').read()
        self.program = program_of(self.f) or os.path.basename(path)
        board = sh7058.parse_board(['dcar'] + list(argv))
        self.busm = sh7058.Bus(self.f, board)
        self.cpu = sh2fast.CSH2(self.busm, hw=True)
        self.busm.cpu = self.cpu; self.busm.poll_break = False
        self.cpu.reset()
        self.pclk = sh7058.TICK * periph.PCLK // periph.ICLK
        # --tap: every UDS answer with the RAM it reports on (me9/vcar.py Tap; TAP_ID above)
        self.tap = None
        if tap:
            self.tap = _tap_class()(tap, self.ram)
        self.e = _E(self.cpu); self.bus = _Bus(self.cpu, self.tap)
        self._errs = 0; self._ms = 0

    def _run(self, n):
        k = max(1, int(n) // sh7058.TICK)
        while k:
            s = min(k, 16384); k -= s
            self.cpu.run_sys(s, sh7058.TICK, self.pclk)
            if self.tap:
                ms = self.cpu.icount // (CPU_HZ // 1000)
                if ms != self._ms: self._ms = ms; self.tap.tick()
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
        """n bytes of internal RAM (0xFFFF0000-0xFFFFBFFF) or CS1 RAM (0x400000-0x7FFFFF) as the ECU has them"""
        if 0xFFFF0000 <= a and a + n <= 0xFFFFC000: return bytes(self.busm.ram[a - 0xFFFF0000:a - 0xFFFF0000 + n])
        if 0x400000 <= a < 0x800000: return bytes(self.busm.extra[0x400000][a - 0x400000:a - 0x400000 + n])
        return bytes(n)                                # not RAM (the ECU refuses those reads)
