"""
Boot the ME9 P010E500 image on the Python reference core and report how far it gets.

  python me9/boot.py [--insns N] [--part 561|563] [--bin PATH]

Runs from the reset vector (0x100, MSR = 0) in chunks. After each chunk it samples the next
256 instructions; when three samples in a row cover the same small set of PCs (a poll loop)
or the PC is in a known halt, it stops and prints the loop, the registers and the register
accesses the model does not know. Milestones (boot main, application entry, main, ERCOSEK
start, dispatcher) are reported with the instruction count when first reached.
"""
import os, sys, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ppc, bus, periph, me9hw
from tools.common import BIN

MILESTONES = {
    0x1004: 'reset code', 0x1254C: 'boot main', 0x11634: 'PLL setup', 0x12148: 'chip selects',
    0x13220: 'boot exit', 0x910FC: 'application entry', 0x8FF00: 'application crt0',
    0xE7CA0: 'application reset', 0xBFD00: 'main', 0xC1764: 'main: late init',
    0x1A0850: 'ERCOSEK StartOS', 0x1A092C: 'ERCOSEK dispatcher loop',
    0x11200: 'HALT (fatal handler)', 0xF8800: 'HALT (shutdown, main returned)',
}
HALTS = {0x11200, 0xF8800}


def build(path=BIN, part=561, core='py'):
    """core = 'py' (ppc.PPC, the reference) or 'c' (ppcfast.CPPC, needs ppccore.dll)."""
    flash = open(path, 'rb').read()
    regs = periph.Regs()
    b = bus.Bus(flash, regs)
    if core == 'c':
        import ppcfast
        cpu = ppcfast.CPPC(b, partnum=0x35 if part == 561 else 0x36)
    else:
        cpu = ppc.PPC(b, partnum=0x35 if part == 561 else 0x36)
    regs.cpu = cpu
    hw = me9hw.Hardware(cpu, regs, b)
    if core == 'c': cpu.pit_tick = me9hw.PIT_TICK
    cpu.reset(ip=False)
    return cpu, regs, b, hw


def instrument(cpu, reached):
    for a, name in MILESTONES.items():
        real = cpu.decode(a)
        def hook(pc, real=real, name=name):
            if pc not in reached: reached[pc] = (name, cpu.icount)
            return real(pc)
        cpu.icache[a] = hook


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--insns', type=float, default=50e6)
    ap.add_argument('--part', type=int, default=561)
    ap.add_argument('--bin', default=BIN)
    ap.add_argument('--chunk', type=int, default=200000)
    a = ap.parse_args()
    cpu, regs, b, hw = build(a.bin, a.part)
    reached = {}
    instrument(cpu, reached)
    t0 = time.time(); samples = []; why = 'instruction budget used'
    while cpu.icount < a.insns:
        try:
            cpu.run(a.chunk)
            s = set()
            for _ in range(256):
                cpu.step(); s.add(cpu.pc)
        except ppc.Unimplemented as e:
            why = 'unimplemented: %s' % e; break
        if s & HALTS or cpu.pc in HALTS:
            why = 'halt at 0x%X' % cpu.pc; break
        samples.append(frozenset(s))
        if len(samples) >= 3 and len(s) < 64 and samples[-1] == samples[-2] == samples[-3]:
            why = 'stall: loop over %d PCs %s' % (len(s), ' '.join('%X' % p for p in sorted(s)[:16])); break
        samples = samples[-3:]
    dt = time.time() - t0
    print('stopped: %s' % why)
    print('pc %X  instructions %d  %.1f s  %.0f instructions/s' % (cpu.pc, cpu.icount, dt, cpu.icount / dt))
    print('msr %04X lr %X ctr %X cr %08X srr0 %X srr1 %X' % (cpu.msr, cpu.lr, cpu.ctr, cpu.cr, cpu.srr0, cpu.srr1))
    print('r: ' + ' '.join('%d:%X' % (i, v) for i, v in enumerate(cpu.r)))
    print('milestones:')
    for pc, (n, ic) in sorted(reached.items(), key=lambda kv: kv[1][1]):
        print('  %8d  %06X  %s' % (ic, pc, n))
    print('exceptions (last 8):', ' '.join('%X@%X' % (v, s) for _, v, s in cpu.exc_log[-8:]))
    print('SPRs without a model:', ' '.join('%s%d@%X' % (k[0], k[1], v) for k, v in cpu.spr_log.items()))
    print('flash writes (last 8):', ' '.join('%X=%X' % (x, v) for x, n, v in b.flash_writes[-8:]))
    print('unmodelled registers (first 60 by first access):')
    print(regs.report())


if __name__ == '__main__':
    main()
