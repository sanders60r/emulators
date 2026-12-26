"""Run P010E500 for a number of simulated seconds and report ERCOSEK task activity.

    python me9/osstats.py [seconds]

Hooks: ActivateTask (0x19ED4C, r3 = task descriptor: +0 process list, +4 priority) and the
OS's process call sites (blrl; the process address is in LR). Stops on a reset request
(0xF8800, reason in r3) or the fatal halt (0x11200). Simulated time = instructions / CPU_HZ.
"""
import sys, os, time, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot, me9hw

PROC_CALLS = (0x19EC78, 0x19ED1C, 0x19EF40, 0x19F048, 0x19F690, 0x19F7C0, 0x19F8E8, 0x19F8F8,
              0x19F908, 0x19F914, 0x19FB5C, 0x1A04E4, 0x1A055C, 0x1A05D4, 0x1A0908, 0x1A0944,
              0x1A0978, 0x1A09E8, 0x1A13F4)


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    cpu, regs, bus, hw = boot.build()
    acts = collections.defaultdict(list); procs = collections.Counter(); stop = []

    def hook(pc, fn):
        real = cpu.decode(pc)
        def h(p):
            fn(); return real(p)
        cpu.icache[pc] = h
    hook(0x19ED4C, lambda: acts[cpu.r[3]].append(cpu.icount))
    for a in PROC_CALLS:
        hook(a, lambda a=a: procs.__setitem__((a, cpu.lr), procs[(a, cpu.lr)] + 1))
    hook(0xF8800, lambda: stop.append(('reset request', cpu.r[3], cpu.lr, cpu.icount)))
    hook(0x11200, lambda: stop.append(('fatal halt', 0, cpu.lr, cpu.icount)))

    total = int(secs * me9hw.CPU_HZ); t0 = time.time(); step = me9hw.CPU_HZ // 2
    while cpu.icount < total and not stop:
        cpu.run(min(step, total - cpu.icount))
        print('  %.1f s simulated, %.0f s wall, %.2f M instr/s' % (
            cpu.icount / me9hw.CPU_HZ, time.time() - t0, cpu.icount / (time.time() - t0) / 1e6), flush=True)
    wall = time.time() - t0
    print('\nresult:', 'reset request 0x%X from %X at %.3f s' % (stop[0][1], stop[0][2], stop[0][3] / me9hw.CPU_HZ)
          if stop and stop[0][0] == 'reset request' else (str(stop[0]) if stop else 'no reset, no halt'))
    print('simulated %.2f s in %.0f s wall (%.2f M instr/s)' % (cpu.icount / me9hw.CPU_HZ, wall, cpu.icount / wall / 1e6))
    print('clock', {k: v for k, v in me9hw.check_clocks(hw).items()})
    m = hw.monitor
    print('monitor: %d right, %d wrong answers, error counter %d, state byte %d' % (
        m.right, m.wrong, m.ec, bus.rd8(0x7FFFF0 + 0x79AC)))
    print('TB-ref ticks %d, PIT interrupts via SIVEC %d, QSPI frames by PCS %s' % (
        hw.tbref.ticks, hw.intc.taken, dict(sorted(hw.qspi.traffic.items()))))
    print('\ntasks (activations of each task descriptor):')
    print('  descr    prio  procs@      count   mean period ms   first s')
    for d, ts in sorted(acts.items(), key=lambda kv: -len(kv[1])):
        plist = bus.rd32(d); prio = bus.rd32(d + 4)
        per = (ts[-1] - ts[0]) / (len(ts) - 1) / me9hw.CPU_HZ * 1e3 if len(ts) > 1 else 0
        print('  %06X  %4d  %06X  %7d   %10.2f     %.3f' % (d, prio, plist, len(ts), per, ts[0] / me9hw.CPU_HZ))
    print('\nprocesses called (top 40 of %d):' % len(procs))
    for (site, p), n in procs.most_common(40):
        print('  %06X via %06X  %d' % (p, site, n))


if __name__ == '__main__':
    main()
