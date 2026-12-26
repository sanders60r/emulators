"""Lockstep: the C core (sh2core.dll) against the Python reference core (sh2.py) on a real image.

Each core gets its own SH7058 bus and peripheral models, built the same way. After every
instruction the full CPU state is compared; RAM, peripheral state left in the stub registers,
CS1 RAM and the peripheral access logs are compared every 4096 instructions and at the end.
Interrupts are offered to both at the same points and must be taken by both or neither.

    python denso/lockstep.py IMAGE [instructions] [board args as sh7058.py: --pin, --an, --pin-at]
    python denso/lockstep.py IMAGE [instructions] --hw [board args]

--hw checks the C peripherals too: the reference (sh2.py + periph.py, run as sh7058.run runs
them) against the C core with the C peripherals (sh7058hw.c) running whole chunks in C
(sh_run_sys). CPU state is compared after every chunk of TICK instructions; RAM, CS1 RAM, stub
registers and every byte of every C-modelled register every 64 chunks; interrupt, timer, DMA,
watchdog, SCI and board-input counts at the end.
"""
import sys, os, collections, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sh2, sh2fast, sh7058, periph

REGS = ('pc', 'sr', 'gbr', 'vbr', 'mach', 'macl', 'pr', 'fpul', 'fpscr', 'icount', 'slot', 'halted')


def state(c):
    d = {k: getattr(c, k) for k in REGS}
    d['halted'] = bool(d['halted'])
    for i in range(16): d['r%d' % i] = c.r[i]; d['fr%d' % i] = c.f[i]
    return d


def mem_diff(pb, cb):
    out = []
    if pb.ram != cb.ram:
        i = next(i for i in range(len(pb.ram)) if pb.ram[i] != cb.ram[i])
        out.append('RAM first differs at %08X: py %02X c %02X' % (sh7058.RAM0 + i, pb.ram[i], cb.ram[i]))
    if pb.io != cb.io: out.append('stub registers differ: %s' % sorted(set(pb.io.items()) ^ set(cb.io.items()))[:6])
    for lo in pb.extra:
        if pb.extra[lo] != cb.extra[lo]: out.append('area %X differs' % lo)
    if pb.log != cb.log: out.append('peripheral access logs differ: %s' % list((pb.log - cb.log) + (cb.log - pb.log))[:4])
    return out


HW_RANGES = [(0xFFFFEC10, 0xFFFFEC14), (0xFFFFECB0, 0xFFFFED1C), (0xFFFFF000, 0xFFFFF028),
             (0xFFFFF400, 0xFFFFF700), (0xFFFFF710, 0xFFFFF720), (0xFFFFF800, 0xFFFFF880),
             (0xFFFFD000, 0xFFFFE000)]


def hw_diff(pb, cc):
    out = []
    for lo, hi in HW_RANGES:
        for a in range(lo, hi):
            m = pb.model(a); v1 = m.rd(a, 1) if m else None; v2 = cc.peek(a)
            if v1 is None: v1 = pb.io.get(a, 0)            # no model: the stub register
            if v1 != v2: out.append('%08X py %s c %s' % (a, v1, v2))
    return out


def port_stub_diff(pb, cc):
    """ports and the registers kept as written: the Python models against the C store"""
    out, hw = [], cc.hw
    ports = pb.model_by('ports')
    for i, L in enumerate(sh2fast.PORT_LETTERS):
        if (ports.dr[L], ports.ior[L], pb.board.pins[L]) != (hw.dr[i], hw.ior[i], hw.pins[i]):
            out.append('port %s py dr %X ior %X pins %X  c %X %X %X' % (L, ports.dr[L], ports.ior[L], pb.board.pins[L], hw.dr[i], hw.ior[i], hw.pins[i]))
    for a, v in ports.other.items():
        if hw.pother[(a - 0xFFFFF720) // 2] != v: out.append('port register %X py %X c %X' % (a, v, hw.pother[(a - 0xFFFFF720) // 2]))
    stub = bytes(hw.stub)
    if bytes(pb.extra[0xFFFFC000]) != stub[:0x2400]: out.append('HCAN area differs')
    for i in range(0x2400, 0x4000):
        if pb.io.get(0xFFFFC000 + i, 0) != stub[i]: out.append('stub %X py %X c %X' % (0xFFFFC000 + i, pb.io.get(0xFFFFC000 + i, 0), stub[i]))
    return out


def counts(bus):
    sci = bus.model_by('SCI')
    return {'taken': dict(bus.intc.taken), 'ipr': list(bus.intc.ipr), 'cmt': list(bus.model_by('CMT').matches),
            'wdt': dict(bus.wdt.events), 'dma': dict(bus.dmac.done), 'resets': list(bus.resets),
            'sci tx': [bytes(t) for t in sci.tx], 'sci sync': dict(bus.board.sci_log), 'board': dict(bus.board.seen),
            'A/D triggers': dict(bus.model_by('ATU-II').events),
            'CAN sent': [list(t) for t in bus.hcan.tx], 'CAN dropped': list(bus.hcan.dropped)}


def main_hw(path, n):
    img = open(path, 'rb').read()
    pb = sh7058.Bus(img, sh7058.parse_board(sys.argv)); py = sh2.SH2(pb); pb.cpu = py
    cb = sh7058.Bus(img, sh7058.parse_board(sys.argv)); cc = sh2fast.CSH2(cb, hw=True); cb.cpu = cc
    py.reset(); cc.reset()
    TICK = sh7058.TICK; pclk = TICK * periph.PCLK // periph.ICLK
    t0 = time.time(); last = collections.deque(maxlen=8)
    for k in range(n // TICK):
        last.append(py.pc)
        for _ in range(TICK): py.step()
        pb.board.now = py.icount; pb.tick(pclk)
        p = pb.intc.pending()
        if p and py.interrupt(p[1], p[0]): pb.intc.taken[p[1]] += 1
        cc.run_sys(1, TICK, pclk)
        if cc.cb_errors: print('C callback error:', cc.cb_errors[:3]); return 1
        a, b = state(py), state(cc)
        if a != b:
            print('MISMATCH after chunk %d (instruction %d), chunk start pcs %s' % (k + 1, (k + 1) * TICK, ' '.join('%X' % x for x in last)))
            for key in a:
                if a[key] != b[key]: print('  %-7s py %s  c %s' % (key, a[key] if not isinstance(a[key], int) else '%X' % a[key],
                                                                    b[key] if not isinstance(b[key], int) else '%X' % b[key]))
            print('  peripheral differences:', hw_diff(pb, cc)[:8]); return 1
        if k % 64 == 63 or k == n // TICK - 1:
            d = [x for x in mem_diff(pb, cb) if 'logs' not in x and 'stub' not in x and 'area FFFFC000' not in x] + hw_diff(pb, cc) + port_stub_diff(pb, cc)
            if d: print('STATE MISMATCH by instruction %d:' % ((k + 1) * TICK)); [print('  ' + x) for x in d[:12]]; return 1
        if k % 8000 == 7999: print('  %d instructions, pc %X, %.0f s' % ((k + 1) * TICK, py.pc, time.time() - t0), flush=True)
    cc.sync_models()
    c1, c2 = counts(pb), counts(cb)
    bad = [k for k in c1 if c1[k] != c2[k]]
    if bad:
        for k in bad: print('COUNT MISMATCH %s:\n  py %s\n  c  %s' % (k, str(c1[k])[:300], str(c2[k])[:300]))
        return 1
    print('lockstep --hw OK: %d instructions, pc %X, interrupts taken %s, %.0f s'
          % (n // TICK * TICK, py.pc, sorted(c1['taken'].items()), time.time() - t0))
    return 0


def main():
    path = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 1_000_000
    if '--hw' in sys.argv: return main_hw(path, n)
    img = open(path, 'rb').read()
    pb = sh7058.Bus(img, sh7058.parse_board(sys.argv)); py = sh2.SH2(pb); pb.cpu = py
    cb = sh7058.Bus(img, sh7058.parse_board(sys.argv)); cc = sh2fast.CSH2(cb); cb.cpu = cc
    py.reset(); cc.reset()
    last = collections.deque(maxlen=12); t0 = time.time(); taken = collections.Counter()
    TICK = sh7058.TICK
    for i in range(n):
        last.append(py.pc)
        py.step(); cc.step()
        if cc.cb_errors: print('C core callback error:', cc.cb_errors[:3]); return 1
        a, b = state(py), state(cc)
        if a != b:
            print('MISMATCH after instruction %d (pc before: %s)' % (i + 1, ' '.join('%X' % p for p in last)))
            for k in a:
                if a[k] != b[k]: print('  %-7s py %s  c %s' % (k, a[k] if not isinstance(a[k], int) else '%X' % a[k],
                                                                b[k] if not isinstance(b[k], int) else '%X' % b[k]))
            return 1
        if i % TICK == TICK - 1:
            for bus in (pb, cb):
                bus.board.now = bus.cpu.icount; bus.tick(TICK * periph.PCLK // periph.ICLK)
            p1, p2 = pb.intc.pending(), cb.intc.pending()
            if p1 != p2: print('interrupt requests differ at %d: py %s c %s' % (i + 1, p1, p2)); return 1
            if p1:
                t1, t2 = py.interrupt(p1[1], p1[0]), cc.interrupt(p2[1], p2[0])
                if t1 != t2: print('interrupt %d taken by one core only at %d' % (p1[1], i + 1)); return 1
                if t1: taken[p1[1]] += 1
        if i % 4096 == 4095 or i == n - 1:
            d = mem_diff(pb, cb)
            if d: print('MEMORY MISMATCH by instruction %d:' % (i + 1)); [print('  ' + x) for x in d]; return 1
        if i % 500_000 == 499_999: print('  %d instructions in step, pc %X, %.0f s' % (i + 1, py.pc, time.time() - t0), flush=True)
    print('lockstep OK: %d instructions, pc %X, interrupts taken %s, delay-slot PC-relative loads %d, %.0f s'
          % (n, py.pc, sorted(taken.items()), py.slot_pcrel, time.time() - t0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
