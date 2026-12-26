"""TouCAN model (MPC561/563: three modules, A 0x307080, B 0x307480, C 0x307880 above the
internal-register base). Enough for the ECU's own CAN driver:

- transmit: a message buffer whose CS code is set to 0xC (data) or 0xE (remote answer) is sent
  at once: the frame goes to the listeners (on_tx) and the TX log, CODE goes to 0x8 and the
  buffer's IFLAG bit is set. Without this every transmit stayed pending forever (B: MB0-10 all
  at code C after 3 s on 3X25T00).
- receive: inject(ident, data) puts a frame in the first empty receive buffer (code 0x4) whose
  ID matches under its mask (RXGMSK, RX14MSK for MB14, RX15MSK for MB15): code 0x2 (full), or
  0x6 (overrun) if that buffer was full already, sets IFLAG and raises the module's interrupt
  level (CANICR IRL/ILBS) when IMASK allows.
- IFLAG: a flag is cleared by reading it as 1 and then writing 0 to it; TIMER is free running (1 tick per bit time is not modelled: 1 MHz).

Register map (offsets from the module base): 0x00 TCNMCR, 0x04 CANICR, 0x06 CANCTRL0/1,
0x08 PRESDIV/CTRL2, 0x0A TIMER, 0x10 RXGMSK, 0x14 RX14MSK, 0x18 RX15MSK, 0x20 ESTAT,
0x22 IMASK, 0x24 IFLAG, 0x26 RX/TX error counters, 0x80 + 16*k message buffer k:
CS (time stamp 15:8, CODE 7:4, LENGTH 3:0), ID_HIGH, ID_LOW, 8 data bytes."""
import collections
import me9hw

B = me9hw.B
MODULES = (('A', 0x307080), ('B', 0x307480), ('C', 0x307880))


def id_regs(ident, ext):
    """(ID_HIGH << 16 | ID_LOW) for an identifier."""
    if ext:
        hi = ((ident >> 18) & 0x7FF) << 5 | 0x10 | 0x08 | ((ident >> 15) & 7)   # SRR, IDE
        lo = (ident & 0x7FFF) << 1
        return hi << 16 | lo
    return ((ident & 0x7FF) << 5) << 16


def id_of(w):
    hi, lo = w >> 16, w & 0xFFFF
    if hi & 0x08: return ((hi >> 5) << 18) | ((hi & 7) << 15) | (lo >> 1), True
    return hi >> 5, False


class TouCAN:
    def __init__(self, cpu, regs, hw, name, off):
        self.cpu, self.regs, self.hw, self.name = cpu, regs, hw, name
        self.a = B + off
        self.iflag = 0; self.iflag_seen = 0
        self.tx = collections.deque(maxlen=4000)     # (icount, mb, ident, ext, data)
        self.rx = collections.deque(maxlen=4000)
        self.on_tx = []                               # fn(module, ident, ext, data)
        self.overruns = 0; self.dropped = collections.Counter()
        self.cslog = []                               # (icount, pc, mb, cs) of CPU writes to a CS word
        self.rx_ids = collections.Counter()           # (ident, ext) -> times a buffer was armed for it
        self._imb_mine = 0
        for k in range(16):
            a = self.a + 0x80 + 16 * k
            regs.whook[a] = regs.whook[a + 1] = self._cs_write(k)
        for i in (0x24, 0x25):
            regs.rhook[self.a + i] = self._iflag_read
            regs.whook[self.a + i] = self._iflag_write
        for i in (0x0A, 0x0B):
            regs.rhook[self.a + i] = self._timer_read

    # -- registers ---------------------------------------------------------------------------
    def r(self, o, n=2): return self.regs._raw(self.a + o, n)

    def _timer(self): return (self.cpu.icount * 1000000 // me9hw.CPU_HZ) & 0xFFFF

    def _timer_read(self, a, n):
        t = self._timer()
        if n >= 2: return t
        return t >> 8 if a == self.a + 0x0A else t & 0xFF

    def _iflag_read(self, a, n):
        self.iflag_seen |= self.iflag if n >= 2 else (self.iflag & (0xFF00 if a == self.a + 0x24 else 0x00FF))
        if n >= 2: return self.iflag
        return self.iflag >> 8 if a == self.a + 0x24 else self.iflag & 0xFF

    def _iflag_write(self, a, n, v):
        # TouCAN: a flag is cleared by reading it as 1, then writing 0 to it (bits written 1 are
        # left alone). The P1 driver clears one buffer with 'sth ~(1 << k)'.
        lanes = 0xFFFF if n >= 2 else (0xFF00 if a == self.a + 0x24 else 0x00FF)
        if n == 1: v = v << 8 if a == self.a + 0x24 else v
        clear = ~v & lanes & self.iflag_seen
        self.iflag &= ~clear & 0xFFFF; self.iflag_seen &= ~clear & 0xFFFF
        self.update_irq()

    def _cs_write(self, k):
        base = self.a + 0x80 + 16 * k
        def wr(a, n, v):
            self.regs._store(a, n, v)
            cs = self.regs._raw(base, 2)
            if len(self.cslog) < 20000: self.cslog.append((self.cpu.icount, self.cpu.pc, k, cs))
            code = (cs >> 4) & 0xF
            if code in (0xC, 0xE): self.send(k, base, cs)
            elif code == 0x4: self.rx_ids[id_of(self.regs._raw(base + 2, 4))] += 1
        return wr

    # -- transmit ----------------------------------------------------------------------------
    def send(self, k, base, cs):
        ident, ext = id_of(self.regs._raw(base + 2, 4))
        n = min(8, cs & 0xF)
        data = bytes(self.regs.mem.get(base + 6 + i, 0) for i in range(n))
        self.tx.append((self.cpu.icount, k, ident, ext, data))
        self.regs._store(base, 2, (self._timer() & 0xFF) << 8 | 0x80 | (cs & 0xF))
        self.iflag |= 1 << k
        self.update_irq()
        for f in self.on_tx: f(self, ident, ext, data)

    # -- receive -----------------------------------------------------------------------------
    def mask(self, k):
        return self.r(0x14, 4) if k == 14 else self.r(0x18, 4) if k == 15 else self.r(0x10, 4)

    def inject(self, ident, data, ext=None):
        """Deliver a frame; returns the buffer number or None (no buffer listening)."""
        data = bytes(data)[:8]
        for e in ((ext,) if ext is not None else (False, True)):
            want = id_regs(ident, e)
            for k in range(16):
                base = self.a + 0x80 + 16 * k
                cs = self.regs._raw(base, 2); code = (cs >> 4) & 0xF
                if code not in (0x4, 0x2, 0x6): continue
                have = self.regs._raw(base + 2, 4)
                if ((have ^ want) & self.mask(k) & ~0x00100001) or (bool(have >> 16 & 8) != e): continue
                self.regs._store(base + 2, 4, want)
                for i in range(8): self.regs.mem[base + 6 + i] = data[i] if i < len(data) else 0
                newcode = 0x2 if code == 0x4 else 0x6
                if newcode == 0x6: self.overruns += 1
                self.regs._store(base, 2, (self._timer() & 0xFF) << 8 | newcode << 4 | len(data))
                self.iflag |= 1 << k
                self.rx.append((self.cpu.icount, k, ident, e, data))
                self.update_irq()
                return k
        self.dropped[ident] += 1
        return None

    def listening(self):
        """[(mb, ident, ext, mask)] of the receive buffers set up (code 0x4/0x2/0x6)."""
        out = []
        for k in range(16):
            base = self.a + 0x80 + 16 * k
            code = (self.regs._raw(base, 2) >> 4) & 0xF
            if code in (0x4, 0x2, 0x6):
                ident, ext = id_of(self.regs._raw(base + 2, 4))
                out.append((k, ident, ext, self.mask(k)))
        return out

    # -- interrupt ---------------------------------------------------------------------------
    def update_irq(self):
        icr = self.r(0x04)
        lvl = ((icr >> 6) & 3) * 8 + ((icr >> 8) & 7)
        bits = (1 << lvl) if (self.iflag & self.r(0x22)) else 0
        cpu = self.cpu
        if type(cpu).__name__ == 'CPPC':
            cpu.imb = (cpu.imb & ~self._imb_mine) | bits
        else:
            ic = self.hw.intc; ic.imb = (ic.imb & ~self._imb_mine) | bits
        self._imb_mine = bits


class CanBus:
    """The three modules plus periodic frames sent to the ECU: add(module, ident, data, period_s,
    ext=None, fn=None) where fn(t) -> bytes overrides data (counters, checksums). step() delivers
    whatever is due; call it between run chunks (CrankModel's 1 ms event calls it if attached)."""
    def __init__(self, cpu, regs, hw):
        self.cpu = cpu
        self.m = {n: TouCAN(cpu, regs, hw, n, off) for n, off in MODULES}
        self.periodic = []          # [module, ident, ext, data, period_clocks, next_due, fn]

    def add(self, module, ident, data=b'', period_s=0.02, ext=None, fn=None):
        p = max(1, int(period_s * me9hw.CPU_HZ))
        self.periodic.append([module, ident, ext, bytes(data), p, self.cpu.icount + p, fn])

    def step(self):
        now = self.cpu.icount
        for e in self.periodic:
            if now >= e[5]:
                mod, ident, ext, data, p, due, fn = e
                d = fn(now / me9hw.CPU_HZ) if fn else data
                self.m[mod].inject(ident, d, ext)
                e[5] = due + p * max(1, (now - due) // p + 1)

    def summary(self):
        out = []
        for n, t in self.m.items():
            txc = collections.Counter((i, e) for _, _, i, e, _ in t.tx)
            out.append('%s: sent %s; armed for %s; listening %s; dropped %s' % (
                n, ', '.join('0x%X%s x%d' % (i, 'x' if e else '', c) for (i, e), c in sorted(txc.items())) or '-',
                ', '.join('0x%X%s x%d' % (i, 'x' if e else '', c) for (i, e), c in sorted(t.rx_ids.items())) or '-',
                ', '.join('MB%d 0x%X%s' % (k, i, 'x' if e else '') for k, i, e, _ in t.listening()) or '-',
                dict(t.dropped) or '-'))
        return '\n'.join(out)
