"""ME7 emulator driver: CPU + peripherals, chunked run loop, debugging helpers."""
import collections
import c167
import c167_exec  # noqa: attaches step()
from c167 import C167, CPUHalt
from periph import Periph, STATES_PER_INSN
import c167dis as D

CHUNK = 8


class Emu:
    def __init__(self, flash):
        self.cpu = C167(flash)
        self.p = Periph(self.cpu)
        self.hist = collections.Counter()
        self.last = collections.deque(maxlen=64)
        self.breaks = set()
        self.watch_w = {}           # phys -> callback
        self.states = 0

    def run(self, n, profile=False):
        cpu, p = self.cpu, self.p
        step = cpu.step
        done = 0
        while done < n:
            for _ in range(CHUNK):
                if profile:
                    pc = cpu.code_phys()
                    self.hist[pc] += 1
                    self.last.append(pc)
                    if pc in self.breaks:
                        return 'break'
                step()
            done += CHUNK
            st = CHUNK * STATES_PER_INSN
            self.states += st
            p.tick(st)
            p.service()
        return 'ok'

    def run_until_idle_loop(self, n):
        pass

    def rd8(self, a):
        return self.cpu.phys_read8(a)

    def dis(self, a, n=20):
        return D.listing(self.rd8, a, n)

    def regs(self):
        c = self.cpu
        r = ' '.join('R%d=%04X' % (i, c.R(i)) for i in range(16))
        return 'PC=%06X PSW=%04X SP=%04X CP=%04X DPP=%X/%X/%X/%X\n%s' % (
            c.code_phys(), c.psw(), c._r16i(0xFE12), c.cp(),
            c._r16i(0xFE00), c._r16i(0xFE02), c._r16i(0xFE04), c._r16i(0xFE06), r)

    def report(self):
        print(self.regs())
        print("icount", self.cpu.icount, "sim ms %.2f" % (self.states / 40e3))
        print("hot:", ' '.join("%06X:%d" % (a, c) for a, c in self.hist.most_common(12)))
        print("last:", ' '.join("%06X" % a for a in list(self.last)[-24:]))
        print("ints:", {hex(k): v for k, v in self.p.stats.items()})


def make(flash, eeprom=None):
    from periph import SSC, SPIEeprom95x, install_ports, UMAsic
    e = Emu(flash)
    e.ssc = SSC(e.p)
    e.eeprom = SPIEeprom95x(512, 1, eeprom)
    e.um = UMAsic()
    e.ssc.eeprom = e.eeprom
    e.ssc.um = e.um
    install_ports(e.p)
    return e
