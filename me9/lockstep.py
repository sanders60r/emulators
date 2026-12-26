"""
Lockstep check: the Python reference core (ppc.PPC) and the C core (ppcfast.CPPC) run the same
image side by side, each with its own bus, registers and device models. They are compared every
STRIDE instructions: all registers, FPRs, SPR-backed state, the PC and the instruction count, and
every MEMCHK strides also the RAM arrays, the peripheral register store and the device models'
counters. At the first difference the run is repeated up to the start of that stride, then
compared every 32 instructions with the PCs of both cores, to show the first diverging chunk.

    python me9/lockstep.py [seconds] [--bin PATH]
"""
import sys, os, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot, me9hw
from tools.common import BIN

STRIDE = 1024
MEMCHK = 64


def pystate(c):
    return (tuple(c.r), tuple(c.f), c.cr, c.xer, c.lr, c.ctr, c.msr, c.fpscr, c.srr0, c.srr1,
            tuple(c.sprg), c.pc, c.icount)


NAMES = ['r', 'f', 'cr', 'xer', 'lr', 'ctr', 'msr', 'fpscr', 'srr0', 'srr1', 'sprg', 'pc', 'icount']


def diff(a, b):
    out = []
    for n, x, y in zip(NAMES, a, b):
        if x != y:
            if isinstance(x, tuple):
                out += ['%s%d py %X c %X' % (n, i, p, q) for i, (p, q) in enumerate(zip(x, y)) if p != q]
            else:
                out.append('%s py %X c %X' % (n, x, y))
    return out


def memdiff(bp, bc, rp, rc):
    out = []
    for name in ('decram', 'dptram', 'calram', 'cs1', 'cs2', 'cs3'):
        x, y = getattr(bp, name), getattr(bc, name)
        if x != y:
            i = next(k for k in range(len(x)) if x[k] != y[k])
            out.append('%s differs first at +0x%X (py %02X c %02X)' % (name, i, x[i], y[i]))
    native = set(range(0x6FC000, 0x6FC004))      # SIUMCR is kept in the C core, not in Regs
    ks = sorted(k for k in set(rp.mem) | set(rc.mem)
                if k not in native and rp.mem.get(k) != rc.mem.get(k))
    if ks:
        out.append('register store differs at %s' % ', '.join('%X' % k for k in ks[:8]))
    return out


def locate(path, start):
    """Re-run both cores to `start`, then compare per 32-instruction chunk with PC traces."""
    import collections
    p, rp, bp, hp = boot.build(path, core='py')
    c, rc, bc, hc = boot.build(path, core='c')
    if start: p.run(start); c.run(start)
    for _ in range(STRIDE // 32 + 1):
        h = collections.deque(maxlen=64)
        p.run_traced(32, h)
        c.run(32)
        a, b = pystate(p), c.state()
        if a != b:
            pyp = [x for x in h if not isinstance(x, tuple)][-32:]
            cp = c.trace()[-32:]
            k = next((i for i, (x, y) in enumerate(zip(pyp, cp)) if x != y), None)
            print('first differing chunk ends at icount %d' % p.icount)
            print('  state:', '; '.join(diff(a, b)[:12]))
            print('  PCs py:', ' '.join('%X' % x for x in pyp))
            print('  PCs c :', ' '.join('%X' % x for x in cp))
            print('  first PC difference at index', k)
            return
    print('could not reproduce the difference near icount %d' % start)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('seconds', type=float, nargs='?', default=10.0)
    ap.add_argument('--bin', default=BIN)
    a = ap.parse_args()
    total = int(a.seconds * me9hw.CPU_HZ)
    p, rp, bp, hp = boot.build(a.bin, core='py')
    c, rc, bc, hc = boot.build(a.bin, core='c')
    t0 = time.time(); k = 0; last = t0
    while p.icount < total:
        err = []
        for cpu in (p, c):
            try: cpu.run(STRIDE)
            except Exception as e: err.append('%s: %r' % ('py' if cpu is p else 'c', e))
        a_, b_ = pystate(p), c.state()
        bad = diff(a_, b_) + err
        k += 1
        if not bad and k % MEMCHK == 0:
            bad = memdiff(bp, bc, rp, rc)
        if bad:
            print('DIFFERENCE by icount %d:' % p.icount)
            for x in bad[:20]: print('  ' + x)
            locate(a.bin, p.icount - STRIDE)
            return 1
        if time.time() - last > 30:
            last = time.time()
            print('  %.2f s simulated, equal so far (%.0f s wall)' % (p.icount / me9hw.CPU_HZ, last - t0), flush=True)
    bad = memdiff(bp, bc, rp, rc)
    m1, m2 = hp.monitor, hc.monitor
    if (m1.right, m1.wrong, m1.q, m1.ec) != (m2.right, m2.wrong, m2.q, m2.ec): bad.append('monitor state differs')
    if hp.qspi.traffic != hc.qspi.traffic: bad.append('QSPI traffic differs')
    if bad:
        print('DIFFERENCE at the end:', bad); return 1
    print('EQUAL: %d instructions (%.2f simulated s), registers every %d, memory every %d, in %.0f s'
          % (p.icount, p.icount / me9hw.CPU_HZ, STRIDE, STRIDE * MEMCHK, time.time() - t0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
