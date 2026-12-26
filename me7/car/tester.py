"""Virtual tester on the emulated car's CAN bus: speaks Volvo D2 to the ECM the way Antler does
(Common/src/protocols/D2ProtocolCommonSteps.cpp, D2Message.cpp), on emulated time.

Frames to the ECM go on 0x000FFFFE (extended): [ecuId, cmd, ...]; the ECM (ecuId 0x7A) answers
on 0x01200021 (application) or 0x00000021 (primary bootloader). The bus model delivers queued frames all at once, so the tester sends one frame
per bus step and waits for answers by running the emulator.

    t = Tester(car); t.fall_asleep(); t.start_pbl(); t.load_sbl(sbl_bytes, 0x31C000); t.start_sbl(0x31C000)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import R, B

D2_ID, ECM_ANSWER_ID, ECM = 0x000FFFFE, 0x01200021, 0x7A


def d2_checksum(data):
    """Antler's calculateCheckSum: byte sum folded to one byte."""
    s = sum(data)
    while s >> 8:
        s = ((s >> 24) & 0xFF) + ((s >> 16) & 0xFF) + ((s >> 8) & 0xFF) + (s & 0xFF)
    return s


class Tester:
    STEP = 2000            # instructions per bus step while talking (~0.15 ms at SPI 3)

    def __init__(self, car, log=print):
        self.c, self.e, self.bus, self.log = car, car.e, car.bus, log
        self.bus.log_tx = True; self.seen = 0
        self.frames_sent = 0; self.n = 0; self.resets = []
        car.real_resets(True)

    # -- low level -------------------------------------------------------------------------
    def tick(self, n=1):
        for _ in range(n):
            self.e.run(self.STEP); self.n += 1
            if self.c.check_reset(): self.resets.append(self.e.states)
            if self.n % 10 == 0:                      # the car's own frames at their normal rate
                self.c.chunks += 1
                if not self.quiet: self.c.frames.step(self.c.chunks)
            self.bus.step()

    quiet = False          # True after fall_asleep: the rest of the car is silent

    def send(self, payload, ident=D2_ID):
        data = bytes(payload) + bytes(8 - len(payload))
        self.bus.send(ident, data); self.bus.step(); self.frames_sent += 1

    def answers(self):
        """Frames the ECM sent since the last call, any id (as Antler's receive): the application
        answers on 0x01200021, its primary bootloader on 0x00000021."""
        out = list(self.bus.tx[self.seen:])
        self.seen = len(self.bus.tx)
        return out

    def ms(self, t):
        return t / self.e.clock_hz() * 1000.0

    def wait_answer(self, check, timeout_ms=200.0):
        """Run until an ECM answer whose bytes 1.. start with `check` (list) arrives."""
        t0 = self.e.states; lim = timeout_ms / 1000.0 * self.e.clock_hz()
        while self.e.states - t0 < lim:
            self.tick()
            for t, i, d in self.answers():
                if list(d[1:1 + len(check)]) == list(check):
                    return d
        return None

    # -- Antler's D2 steps ------------------------------------------------------------------
    def fall_asleep(self, seconds=2.0):
        """FF 86 every 5 ms for 2 s (fallAsleep): the other modules stop talking."""
        self.quiet = True
        per = 5.0 / 1000.0 * self.e.clock_hz()
        t_end = self.e.states + seconds * self.e.clock_hz(); nxt = self.e.states
        while self.e.states < t_end:
            if self.e.states >= nxt: self.send([0xFF, 0x86]); nxt += per
            self.tick()
        self.answers()

    def start_pbl(self):
        self.send([ECM, 0xC0])
        return self.wait_answer([0xC6], 2000)

    def move_to(self, addr):
        a = [(addr >> s) & 0xFF for s in (24, 16, 8, 0)]
        self.send([ECM, 0x9C] + a)
        return self.wait_answer([0x9C] + a, 1000)

    def write_data(self, data):
        for i in range(0, len(data), 6):
            chunk = data[i:i + 6]
            self.send([ECM, 0xA8 + len(chunk)] + list(chunk))
            self.tick(2)

    def checksum(self, end_addr):
        a = [(end_addr >> s) & 0xFF for s in (24, 16, 8, 0)]
        self.send([ECM, 0xB4] + a)
        return self.wait_answer([0xB1], 3000)

    def load_sbl(self, data, addr):
        if not self.move_to(addr): return 'no answer to 9C %06X' % addr
        self.write_data(data)
        if not self.move_to(addr): return 'no answer to 9C after the data'
        d = self.checksum(addr + len(data))
        if d is None: return 'no checksum answer'
        if d[2] != d2_checksum(data): return 'checksum %02X, expected %02X' % (d[2], d2_checksum(data))
        return None

    def erase(self, addr, timeout_ms=30000):
        """eraseChunk: 9C <addr>, then F8; the SBL answers F9 00 (or F9 02) when done."""
        if not self.move_to(addr): return 'no answer to 9C %06X' % addr
        self.send([ECM, 0xF8])
        t0 = self.e.states; lim = timeout_ms / 1000.0 * self.e.clock_hz()
        while self.e.states - t0 < lim:
            self.tick()
            for t, i, d in self.answers():
                if d[1] == 0xF9 and d[2] in (0, 2): return None
        return 'no F9 answer to the erase'

    def write_chunk(self, data, addr, progress=None):
        """transferData for one chunk: 9C, data in 6-byte frames, 9C, B4 -> B1 checksum."""
        if not self.move_to(addr): return 'no answer to 9C %06X' % addr
        for i in range(0, len(data), 0x6000):
            self.write_data(data[i:i + 0x6000])
            if progress: progress(min(i + 0x6000, len(data)), len(data))
        if not self.move_to(addr): return 'no answer to 9C after the data'
        d = self.checksum(addr + len(data))
        if d is None: return 'no checksum answer'
        if d[2] != d2_checksum(data): return 'checksum %02X, expected %02X' % (d[2], d2_checksum(data))
        return None

    def wake_up(self):
        self.send([0xFF, 0xC8]); self.quiet = False

    def start_sbl(self, addr):
        if not self.move_to(addr): return 'no answer to 9C %06X' % addr
        self.send([ECM, 0xA0])
        return None if self.wait_answer([0xA0], 1000) else 'no answer to A0'
