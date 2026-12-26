"""SH7058 bus: on-chip flash (1 MB at 0), on-chip RAM (48 KB at 0xFFFF0000), peripheral
registers (0xFFFFE400-0xFFFFFFFF). Modelled peripherals (periph.py: INTC, DMAC, ports, WDT, CMT,
SCI, A/D) answer from the hardware manual; the rest are stubs that remember what was written.
Every peripheral access is logged with the PC.

    python denso/sh7058.py IMAGE [instructions] [--core c] [--pin PA13=0 ...] [--an 5=512 ...]

--core c runs the C core with the C peripherals (sh2core.dll + sh7058hw.c, checked against
sh2.py + periph.py by lockstep.py --hw): CPU, timers and interrupts all run in C, Python only
for ports, stub registers and board events. The hot-page and last-PC lists are then sampled
once per 1M instructions, and peripheral accesses are counted without their PCs.
"""
import collections, struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sh2, periph

FLASH_END = 0x100000
RAM0, RAM1 = 0xFFFF0000, 0xFFFFC000
IO0 = 0xFFFFE400
# Other areas of the address map (hardware manual table 9.3), each counted when used:
#   CS1 space 0x400000-0x7FFFFF: an external chip on the board, used as RAM by the code (BH10 and
#     1E10 test and use 0x400000-0x41BFFF). Backed as RAM; the chip's real size is not known.
#   0xFFFFC000-0xFFFFE3FF: on-chip peripheral area: HCAN0 at 0xFFFFD000, HCAN1 at 0xFFFFD800
#     (periph.HCAN); the rest of it is kept as written.
#   0xFFFEE000-0xFFFEFFFF: reserved on the SH7058 (production silicon has nothing there; the code
#     probes it for a development-tool mailbox, "WREQ"/"WACK"). Reads 0, writes are dropped.
EXTRA = [('CS1 external RAM', 0x00400000, 0x00800000), ('peripheral area 0xFFFFC000-0xFFFFE3FF, no model', 0xFFFFC000, 0xFFFFE400)]
RESERVED = (0xFFFEE000, 0xFFFF0000)


class Bus:
    def __init__(self, image, board=None):
        self.flash = bytearray(image[:FLASH_END].ljust(FLASH_END, b'\xff'))
        self.ram = bytearray(RAM1 - RAM0)
        self.io = {}                       # address -> byte last written
        self.board = board or periph.Board()
        self.intc = periph.INTC(self.board)
        self.dmac = periph.DMAC(self)
        self.wdt = periph.WDT(self.on_reset)
        ad = periph.AD(self.board)
        self.hcan = periph.HCAN()
        self.models = [self.intc, self.dmac, periph.Ports(self.board), self.wdt, periph.CMT(),
                       periph.SCI(self.board), ad, periph.ATU(ad), self.hcan]
        self.intc.sources = [m for m in self.models if m is not self.intc]
        self.resets = []
        self.log = collections.Counter()   # (pc, addr, size, 'r'/'w') -> count
        self.first = {}                    # (pc, addr, size, dir) -> first value
        self.unmapped = collections.Counter()
        self.extra = {lo: bytearray(hi - lo) for _, lo, hi in EXTRA}
        self.extra_use = collections.Counter()
        self.cpu = None
        self.poll = collections.Counter()  # (pc, addr) -> identical reads in a row
        self.broken = collections.Counter()  # registers the poll breaker answered: PROVISIONAL
        self.poll_break = False            # diagnostic only (--poll-break): no longer needed

    def _pc(self): return self.cpu.pc if self.cpu else 0

    def model(self, a):
        for m in self.models:
            if m.lo <= a < m.hi: return m
        return None

    def on_reset(self, kind):
        self.resets.append((kind, self.cpu.icount if self.cpu else 0, self.cpu.pc if self.cpu else 0))
        if self.cpu: self.cpu.reset()

    def tick(self, pclk):
        for m in self.models: m.tick(pclk)

    def model_by(self, name):
        return next(m for m in self.models if m.name == name)

    def _rd(self, a, n):
        if a < FLASH_END: return int.from_bytes(self.flash[a:a + n], 'big')
        if RAM0 <= a < RAM1: o = a - RAM0; return int.from_bytes(self.ram[o:o + n], 'big')
        if a >= IO0 or self.hcan.lo <= a < self.hcan.hi:
            m = self.model(a)
            if m is not None:
                v = m.rd(a, n)
                if v is not None: self._note(a, n, 'r', v); return v
            v = int.from_bytes(bytes(self.io.get(a + i, 0) for i in range(n)), 'big')
            k = (self._pc(), a)
            self.poll[k] += 1
            if self.poll_break and self.poll[k] >= 1000:
                # diagnostic only (--poll-break): code polling an unmodelled register 1,000 times
                # waits for a status bit; answer all ones once and record it.
                self.poll[k] = 0; self.broken[(a, n)] += 1; v = (1 << (8 * n)) - 1
            self._note(a, n, 'r', v); return v
        for name, lo, hi in EXTRA:
            if lo <= a < hi:
                self.extra_use[('r', name)] += 1; o = a - lo
                return int.from_bytes(self.extra[lo][o:o + n], 'big')
        if RESERVED[0] <= a < RESERVED[1]: self.extra_use[('r', 'reserved, read as 0')] += 1; return 0
        self.unmapped[('r', a & ~0xFFF)] += 1
        return 0

    def _wr(self, a, n, v):
        if a < FLASH_END: self.unmapped[('w-flash', a & ~0xFFF)] += 1; return
        if RAM0 <= a < RAM1: o = a - RAM0; self.ram[o:o + n] = v.to_bytes(n, 'big'); return
        if a >= IO0 or self.hcan.lo <= a < self.hcan.hi:
            self._note(a, n, 'w', v)
            m = self.model(a)
            if m is not None and m.wr(a, n, v): return
            for i, byte in enumerate(v.to_bytes(n, 'big')): self.io[a + i] = byte
            return
        for name, lo, hi in EXTRA:
            if lo <= a < hi:
                self.extra_use[('w', name)] += 1; o = a - lo
                self.extra[lo][o:o + n] = v.to_bytes(n, 'big'); return
        if RESERVED[0] <= a < RESERVED[1]: self.extra_use[('w', 'reserved, dropped')] += 1; return
        self.unmapped[('w', a & ~0xFFF)] += 1

    def _note(self, a, n, d, v):
        k = (self._pc() - 2, a, n, d)        # the cpu has already moved pc on
        self.log[k] += 1
        self.first.setdefault(k, v)

    def rd8(self, a): return self._rd(a & 0xFFFFFFFF, 1)
    def rd16(self, a): return self._rd(a & 0xFFFFFFFF, 2)
    def rd32(self, a): return self._rd(a & 0xFFFFFFFF, 4)
    def wr8(self, a, v): self._wr(a & 0xFFFFFFFF, 1, v & 0xFF)
    def wr16(self, a, v): self._wr(a & 0xFFFFFFFF, 2, v & 0xFFFF)
    def wr32(self, a, v): self._wr(a & 0xFFFFFFFF, 4, v & 0xFFFFFFFF)


TICK = 64                                   # instructions between peripheral updates
POLL_BREAK = False   # --poll-break: answer all ones once to a stub register polled 1,000 times (diagnostic)


def run(path, n=2_000_000, board=None, core='py'):
    img = open(path, 'rb').read()
    bus = Bus(img, board)
    if core == 'c':
        import sh2fast; cpu = sh2fast.CSH2(bus, hw=True)
    else: cpu = sh2.SH2(bus)
    bus.cpu = cpu
    bus.poll_break = POLL_BREAK
    cpu.reset()
    seen = collections.Counter()
    last = []
    taken = bus.intc.taken
    if core == 'c':                        # CPU, peripherals and interrupts all in C
        pclk = TICK * periph.PCLK // periph.ICLK; left = n // TICK
        while left:
            k = min(left, 16384); left -= k
            pc = cpu.pc; seen[pc & ~0xFF] += k * TICK; last.append(pc); del last[:-16]
            cpu.run_sys(k, TICK, pclk); cpu.can_drain()
            if cpu.cb_errors: print('stopped near %06X: %r' % (cpu.pc, cpu.cb_errors[:3])); break
        cpu.sync_models()
        return cpu, bus, seen, last
    for i in range(n):
        pc = cpu.pc
        seen[pc & ~0xFF] += 1
        last.append(pc); del last[:-16]
        try:
            cpu.step()
        except Exception as e:
            print('stopped at %06X after %d: %r' % (pc, i, e)); break
        if i % TICK == TICK - 1:
            bus.board.now = cpu.icount
            bus.tick(TICK * periph.PCLK // periph.ICLK)
            p = bus.intc.pending()
            if p and cpu.interrupt(p[1], p[0]): taken[p[1]] += 1
    return cpu, bus, seen, last


def parse_board(args):
    """--pin PA13=0   --an 5=512   --pin-at PA13=1@2000000 (pin level from that instruction on)"""
    pins, analog, timed = {}, {}, []
    for i, a in enumerate(args):
        if i + 1 >= len(args): continue
        if a in ('--pin', '--an'):
            k, v = args[i + 1].split('='); (pins if a == '--pin' else analog)[k] = int(v, 0)
        elif a == '--pin-at':
            k, rest = args[i + 1].split('='); v, t = rest.split('@'); timed.append((int(t), k, int(v)))
    return periph.Board(pins, analog, timed)


if __name__ == '__main__':
    if '--poll-break' in sys.argv: POLL_BREAK = True
    cpu, bus, seen, last = run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 2_000_000,
                               parse_board(sys.argv), 'c' if '--core' in sys.argv and sys.argv[sys.argv.index('--core') + 1] == 'c' else 'py')
    print('pc %08X  sr %08X  vbr %08X  r15 %08X  icount %d' % (cpu.pc, cpu.sr, cpu.vbr, cpu.r[15], cpu.icount))
    print('last pcs', ' '.join('%X' % p for p in last))
    print('hot 256-byte pages', [('%X' % k, v) for k, v in seen.most_common(10)])
    io = collections.Counter()
    for (pc, a, nn, d), c in bus.log.items(): io[(a, d)] += c
    print('peripheral registers touched', len({a for a, _ in io}), [('%X%s' % (a, d), c) for (a, d), c in io.most_common(25)])
    print('unmapped', bus.unmapped.most_common(10))
    print('other areas used', [('%s %s' % k, v) for k, v in bus.extra_use.most_common()])
    print('poll breaker answered (diagnostic, off unless --poll-break)', [('%X/%d' % k, v) for k, v in bus.broken.most_common(20)])
    print('interrupts taken', sorted(bus.intc.taken.items()), ' IPR', ' '.join('%04X' % x for x in bus.intc.ipr))
    cmt = bus.model_by('CMT'); sci = bus.model_by('SCI')
    print('CMT compare matches', cmt.matches, ' WDT', dict(bus.wdt.events), ' resets', bus.resets[:5])
    print('DMA', dict(bus.dmac.done))
    for c in range(5):
        if sci.tx[c]: print('SCI%d sent %d bytes: %s' % (c, len(sci.tx[c]), sci.tx[c][:64].hex(' ')))
    for c, x in bus.board.sci_log.items():
        print('SCI%d sync exchanges %d: %s' % (c, len(x), ' '.join('%02X>%02X' % e for e in x[:24])))
    print('board inputs read', sorted(bus.board.seen.items())[:40])
