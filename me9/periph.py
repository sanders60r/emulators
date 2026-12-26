"""
ME9 (MPC561/563) register space for the reference core.

Every register is backed by a byte store, so a read returns what was last written (0 at reset).
Registers with behaviour get a read and/or write hook. Every access to an address without a
hook is counted in `unknown` (address -> [reads, writes, first PC]) so the bring-up log can show
what the firmware touched. Nothing here is fatal.
"""
import collections

BASE = 0x400000          # internal space base (IMMR[ISB] = 1)

NAMES = {
    0x2FC000: 'SIUMCR', 0x2FC004: 'SYPCR', 0x2FC00E: 'SWSR', 0x2FC010: 'SIPEND', 0x2FC014: 'SIMASK',
    0x2FC018: 'SIEL', 0x2FC01C: 'SIVEC', 0x2FC020: 'TESR', 0x2FC024: 'SGPIODT1', 0x2FC028: 'SGPIODT2',
    0x2FC02C: 'SGPIOCR', 0x2FC030: 'EMCR', 0x2FC038: 'PDMCR', 0x2FC03C: 'PDMCR2',
    0x2FC100: 'BR0', 0x2FC104: 'OR0', 0x2FC108: 'BR1', 0x2FC10C: 'OR1', 0x2FC110: 'BR2',
    0x2FC114: 'OR2', 0x2FC118: 'BR3', 0x2FC11C: 'OR3', 0x2FC140: 'DMBR', 0x2FC144: 'DMOR',
    0x2FC178: 'MSTAT', 0x2FC200: 'TBSCR', 0x2FC204: 'TBREF0', 0x2FC208: 'TBREF1', 0x2FC220: 'RTCSC',
    0x2FC224: 'RTC', 0x2FC228: 'RTSEC', 0x2FC22C: 'RTCAL', 0x2FC240: 'PISCR', 0x2FC244: 'PITC',
    0x2FC248: 'PITR', 0x2FC280: 'SCCR', 0x2FC284: 'PLPRCR', 0x2FC288: 'RSR', 0x2FC28C: 'COLIR',
    0x2FC290: 'VSRMCR', 0x2FC800: 'UC3FMCR', 0x2FC804: 'UC3FMCRE', 0x2FC808: 'UC3FCTL',
    0x380000: 'CALRAM_MCR', 0x307F80: 'UMCR', 0x300000: 'DPTMCR',
}


def name(a):
    off = a - BASE
    for k in (off, off & ~3, off & ~1):
        if k in NAMES: return NAMES[k] + ('' if k == off else '+%d' % (off - k))
    for lo, hi, n in ((0x304000, 0x304400, 'TPU3_A'), (0x304400, 0x304800, 'TPU3_B'),
                      (0x304800, 0x304C00, 'QADC_A'), (0x304C00, 0x305000, 'QADC_B'),
                      (0x305000, 0x305400, 'QSMCM'), (0x306000, 0x307000, 'MIOS14'),
                      (0x307080, 0x307480, 'TouCAN_A'), (0x307480, 0x307880, 'TouCAN_B'),
                      (0x307880, 0x307C80, 'TouCAN_C'), (0x2F8000, 0x2FC000, 'BBC'),
                      (0x300000, 0x302000, 'DPTRAM_ctl')):
        if lo <= off < hi: return '%s+0x%X' % (n, off - lo)
    return '?'


class Regs:
    def __init__(self, cpu_ref=None):
        self.mem = {}                       # byte address -> value
        self.rhook = {}                     # register address -> fn(addr, n) -> value
        self.whook = {}                     # register address -> fn(addr, n, value)
        self.unknown = collections.OrderedDict()
        self.cpu = cpu_ref                  # set later, for PCs in the log
        self.log = []                       # (pc, 'r'/'w', addr, n, value) for watched addresses
        self.watch = set()

    def _raw(self, a, n):
        v = 0
        for i in range(n): v = (v << 8) | self.mem.get(a + i, 0)
        return v

    def _store(self, a, n, v):
        for i in range(n): self.mem[a + i] = (v >> (8 * (n - 1 - i))) & 0xFF

    def _note(self, a, kind):
        e = self.unknown.get(a)
        if e is None:
            e = self.unknown[a] = [0, 0, self.cpu.pc if self.cpu else 0]
        e[0 if kind == 'r' else 1] += 1

    def read(self, a, n):
        h = self.rhook.get(a)
        if h is not None: v = h(a, n)
        else:
            self._note(a, 'r'); v = self._raw(a, n)
        if a in self.watch: self.log.append((self.cpu.pc if self.cpu else 0, 'r', a, n, v))
        return v

    def write(self, a, n, v):
        if a in self.watch: self.log.append((self.cpu.pc if self.cpu else 0, 'w', a, n, v))
        h = self.whook.get(a)
        if h is not None: h(a, n, v)
        else:
            self._note(a, 'w'); self._store(a, n, v)

    def report(self, limit=60):
        out = []
        for a, (rd, wr, pc) in list(self.unknown.items())[:limit]:
            out.append('  %08X %-14s r%-6d w%-6d first pc %X' % (a, name(a), rd, wr, pc))
        return '\n'.join(out)
