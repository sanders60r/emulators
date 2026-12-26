"""Emulator traces of ME9 programs for disassembly and naming work.

    python me9/trace_export.py OUTDIR                    the eight P1 programs (ME9_programs.md)
    python me9/trace_export.py OUTDIR IMAGE [IMAGE ...]  given images (3X25T00 too)
    options: --idle S (seconds at 800 rpm, default 6)  --rev S (seconds at 2500 / 4000 rpm, default 3)

Each program runs on the bench as Me9Car does (its own code on the PowerPC core, TouCAN with
canfeed's module frames for P1 programs, crank model, immobiliser held as matched):
boot (power-on to 0.05 s), cranking to idle, idle at 800 rpm, 2500 rpm, 4000 rpm, back to idle.
Nothing is faked beyond that, so code for faults the bench does not raise, for diagnostics
nobody asks, or for other hardware variants does not show as run.

OUTDIR/<program>/ gets:
  README.txt          what was run, how long, instruction counts per phase
  exec.csv            start,end,words,max_count,first_phase: each run of executed words
                      (addresses are image offsets; code runs from 0x000000-0x1FFFFF)
  exec_counts.bin     0x80000 little-endian u32: times each word ran (index = offset / 4)
  flash_reads.csv     offset,end,reads,last_pc,lr: data loads from the image (calibration,
                      tables, constants), runs of bytes with the same last reading PC; a loop
                      that reads the whole image (checksum) is found on a first run and left
                      out on a second, named in README.txt
  ram_writes.csv      addr,end,writes,first_pc,last_pc  (CALRAM 0x7F8000-0x7FFFFF, CS1 RAM
  ram_reads.csv       addr,end,reads,last_pc             0x800000-0x83FFFF; runs of bytes)
  registers.csv       pc,addr,size,dir,count,first_value,last_value: every access that left
                      the CPU's own memory (on-chip modules: USIU, MIOS, QADC, TouCAN, QSMCM,
                      UIMB, external chips); the PC is the instruction that made it
  Code the program copies to RAM and runs there (the boot's flash check at 0x6F8000 on
  P010E500) shows in registers.csv by its RAM PC, but not in exec.csv (flash words only).
The run does not change what the program sees (the maps only count); the same images run
with lockstep.py as before.
"""
import collections
import csv
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot, me9hw, enginerun

HZ = me9hw.CPU_HZ


class Recorder:
    def __init__(self, cpu):
        self.cpu = cpu
        self.x = cpu.exec_map()
        self.w = cpu.write_map()
        self.r = cpu.read_map()
        self.f = cpu.flash_map()
        self.first = {}
        self.regs = {}
        bus = cpu.bus
        rd0, wr0 = bus._slow_rd, bus._slow_wr

        def rd(a, n):
            v = rd0(a, n); self._note(a, n, 'R', v); return v

        def wr(a, n, v):
            self._note(a, n, 'W', v); return wr0(a, n, v)
        bus._slow_rd, bus._slow_wr = rd, wr

    def _note(self, a, n, d, v):
        k = (self.cpu.s.pc, a, n, d)
        e = self.regs.get(k)
        if e is None: self.regs[k] = [1, v, v]
        else: e[0] += 1; e[2] = v

    def phase_done(self, name):
        x = self.x; first = self.first
        for i in range(0x80000):
            if x[i] and i not in first: first[i] = name


def runs(idx_vals, step, key):
    """Group consecutive indices whose key() matches into (start, end, items)."""
    out = []
    for i, v in idx_vals:
        if out and i == out[-1][1] + 1 and key(out[-1][2][-1][1]) == key(v):
            out[-1][1] = i; out[-1][2].append((i, v))
        else:
            out.append([i, i, [(i, v)]])
    return out


def ram_addr(i): return 0x7F8000 + i if i < 0x8000 else 0x800000 + i - 0x8000


def export(path, outdir, idle=6.0, rev=3.0, log=print, skip=()):
    import vcar, engine
    built = {}
    real_build = boot.build

    def build(*a, **k):                       # maps on from the first instruction
        cpu, regs, b, hw = real_build(*a, **k)
        built['rec'] = Recorder(cpu)
        cpu.flash_map_skip(list(skip))
        return cpu, regs, b, hw
    boot.build = build
    try:
        car = vcar.Me9Car(path, rpm=0, log=log)     # runs the boot (0.05 s)
    finally:
        boot.build = real_build
    rec = built['rec']; cpu = car.cpu
    phases = []

    def phase(name, rpm, seconds):
        if rpm is not None: car.set_rpm(rpm)
        i0 = cpu.icount
        n = int(seconds * HZ)
        while cpu.icount - i0 < n: car.step(min(2_000_000, n - (cpu.icount - i0)))
        rec.phase_done(name); phases.append((name, rpm, seconds, cpu.icount - i0))
    rec.phase_done('boot'); phases.append(('boot', 0, 0.05, cpu.icount))
    phase('crank', 250, 1.0)
    phase('idle', 800, idle)
    phase('2500rpm', 2500, rev)
    phase('4000rpm', 4000, rev)
    phase('idle2', 800, 1.0)

    prog = car.program
    d = os.path.join(outdir, prog); os.makedirs(d, exist_ok=True)
    x = rec.x
    with open(os.path.join(d, 'exec_counts.bin'), 'wb') as f:
        f.write(struct.pack('<%dI' % 0x80000, *x))
    ex = [(i, (x[i], rec.first.get(i, ''))) for i in range(0x80000) if x[i]]
    with open(os.path.join(d, 'exec.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['start', 'end', 'words', 'max_count', 'first_phase'])
        for s, e, items in runs(ex, 1, lambda v: v[1]):
            w.writerow(['0x%06X' % (4 * s), '0x%06X' % (4 * e + 3), e - s + 1, max(v[0] for _, v in items), items[0][1][1]])
    fc, fpc, flr = rec.f
    fr = [(i, (fc[i], fpc[i], flr[i])) for i in range(0x200000) if fc[i]]
    with open(os.path.join(d, 'flash_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['offset', 'end', 'reads', 'last_pc', 'lr'])
        for s, e, items in runs(fr, 1, lambda v: v[1]):
            w.writerow(['0x%06X' % s, '0x%06X' % e, max(v[0] for _, v in items), '0x%06X' % items[0][1][1], '0x%06X' % items[0][1][2]])
    wc, wf, wl = rec.w
    wr = [(i, (wc[i], wf[i], wl[i])) for i in range(len(wc)) if wc[i]]
    with open(os.path.join(d, 'ram_writes.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'writes', 'first_pc', 'last_pc'])
        for s, e, items in runs(wr, 1, lambda v: (v[1], v[2])):
            w.writerow(['0x%06X' % ram_addr(s), '0x%06X' % ram_addr(e), max(v[0] for _, v in items), '0x%06X' % items[0][1][1], '0x%06X' % items[0][1][2]])
    rc, rl = rec.r
    rr = [(i, (rc[i], rl[i])) for i in range(len(rc)) if rc[i]]
    with open(os.path.join(d, 'ram_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'reads', 'last_pc'])
        for s, e, items in runs(rr, 1, lambda v: v[1]):
            w.writerow(['0x%06X' % ram_addr(s), '0x%06X' % ram_addr(e), max(v[0] for _, v in items), '0x%06X' % items[0][1][1]])
    with open(os.path.join(d, 'registers.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pc', 'addr', 'size', 'dir', 'count', 'first_value', 'last_value'])
        for (pc, a, n, dr), (c, v0, v1) in sorted(rec.regs.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            w.writerow(['0x%06X' % pc, '0x%08X' % a, n, dr, c, '0x%X' % (v0 & 0xFFFFFFFF), '0x%X' % (v1 & 0xFFFFFFFF)])
    by_pc = collections.Counter()
    for i, v in fr: by_pc[v[1]] += 1
    scanners = [pc for pc, n in by_pc.items() if n >= 0x40000]
    words = len(ex)
    with open(os.path.join(d, 'README.txt'), 'w') as f:
        f.write('%s  image %s\n' % (prog, path))
        f.write('made by me9/trace_export.py (emulators\\me7); bench as in me9/vcar.py, CAN module frames %s\n'
                % ('on' if car.feeding else 'off'))
        f.write('phases (name, rpm, seconds, instructions):\n')
        for p in phases: f.write('  %-8s %5s %5.2f %d\n' % p)
        f.write('executed: %d words (%d KB of code) in %d runs\n' % (words, words * 4 // 1024, sum(1 for _ in runs(ex, 1, lambda v: v[1]))))
        f.write('resets asked by the ECU: %d\n' % len(car.hw.reset_requests))
        if skip: f.write('flash_reads.csv leaves out the reads of %s (a loop that reads the whole image, '
                         'e.g. the background checksum)\n' % ', '.join('0x%06X' % p for p in skip))
        f.write(__doc__.split('OUTDIR/<program>/ gets:')[1].split('The run does not')[0])
    log('%s: %d words executed, %d flash bytes read, %d RAM bytes written, %d register access sites, %d resets'
        % (prog, words, len(fr), len(wr), len(rec.regs), len(car.hw.reset_requests)))
    return prog, scanners


def main():
    a = sys.argv[1:]
    idle = rev = None
    if '--idle' in a: i = a.index('--idle'); idle = float(a[i + 1]); del a[i:i + 2]
    if '--rev' in a: i = a.index('--rev'); rev = float(a[i + 1]); del a[i:i + 2]
    out, imgs = a[0], a[1:]
    if not imgs: imgs = [p for _, p in enginerun.programs() if p]
    for p in imgs:
        args = (p, out, idle if idle is not None else 6.0, rev if rev is not None else 3.0)
        prog, scan = export(*args)
        if scan:                       # a loop read most of the image: run again without it
            print('%s: leaving out the whole-image reader(s) %s and running again'
                  % (prog, ', '.join('0x%06X' % x for x in scan)))
            export(*args, skip=scan)


if __name__ == '__main__':
    main()
