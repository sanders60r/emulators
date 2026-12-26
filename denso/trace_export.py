"""Emulator traces of Denso SH7058 programs (BH10, 1E10, ...) for disassembly and naming work.

    python denso/trace_export.py OUTDIR                    BH10 and 1E10 (the images in IMAGES)
    python denso/trace_export.py OUTDIR KEY|IMAGE [...]    given images; KEY is v8 or si6
    options: --keyon S (seconds key on, inputs still, default 2)  --sweep S (seconds with the
             analog inputs moving, default 8)

Each program runs as dcar.DensoCar runs it behind the virtual cable (its own code on the C SH-2E
core, sh7058hw.c peripherals and interrupts, the board pins it needs). There is no engine model:
the key is on and the engine is off, so crank / cam / injection timing code does not run.
Phases:
  boot     power-on to 0.5 s (the boot, the jump to the app, the OS start)
  keyon    key on, every analog input at its board default
  sweep    each analog input AN0-AN31 moves as its own slow triangle (10-bit 100..900,
           periods 1.5-4.6 s), so the A/D, filter and sensor code runs on changing values
  diag     the requests a tester sends: OBD mode 01 PIDs 00-A0, mode 09, and UDS 22 for
           F180-F1B0 (the software / part identifiers), each answered before the next
Nothing is faked beyond that.

OUTDIR/<program>/ gets:
  README.txt          what was run, how long, instruction counts per phase
  exec.csv            start,end,halfwords,max_count,first_phase: each run of executed
                      instruction halfwords (addresses = flash offsets, 0x000000-0x0FFFFF)
  exec_counts.bin     0x80000 little-endian u32: times each halfword ran (index = offset / 2)
  flash_reads.csv     offset,end,reads,last_pc: data loads from flash (calibration, tables,
                      constants, literal pools), runs of bytes with the same last reading PC;
                      a loop that reads most of the image (checksum) is found on a first run
                      and left out on a second, named below
  ram_writes.csv      addr,end,writes,first_pc,last_pc   on-chip RAM 0xFFFF0000-0xFFFFBFFF and
  ram_reads.csv       addr,end,reads,last_pc             CS1 RAM 0x400000-0x43FFFF; runs of bytes
                                                         with the same PCs
  registers.csv       pc,addr,size,dir,count,first_value,last_value: every access outside
                      flash and RAM (on-chip modules 0xFFFFC000-0xFFFFFFFF, CS1 past
                      0x43FFFF); the PC is the instruction that made it. DMA
                      transfers show under the CPU's PC at that moment.
  ram_keyon.bin       on-chip RAM (48 KB, 0xFFFF0000) at the end of keyon
  ram_sweep.bin       the same at the end of sweep (inputs moving; engine still off)
  cs1_keyon.bin, cs1_sweep.bin   CS1 RAM 0x400000-0x43FFFF (256 KB)
These are emulated, not read from a car.
"""
import collections
import csv
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dcar, sh7058

ARCH = r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso'
IMAGES = {
    'v8': (ARCH + '/V_D8N44AU_41_BH10/BH10_001_07w33_US_BASE_RC6/64F7058 Flash Bench.bin', []),
    'si6': (ARCH + '/V_E6T30_50_1E10/SI6T_1E10_034_10w48_EU_AUT/backup.bin', ['--pin', 'PF15=1', '--pin-at', 'PA13=1@1500000']),
    'b1': (os.path.join(HERE, 'images', '1B10_plain.bin'), ['--pin', 'PF15=1', '--pin-at', 'PA13=1@1500000']),   # convert_1b10.py
}
NAMES = {'1B10_plain.bin': 'V_E6T30_50_1B10'}   # images whose identifier fields are blank
HZ = dcar.CPU_HZ
F, R = 0x100000, 0xC000 + 0x40000            # on-chip RAM, then CS1 0x400000-0x43FFFF


def raddr(i): return 0xFFFF0000 + i if i < 0xC000 else 0x400000 + i - 0xC000


def runs_split(items, key):
    """runs() that does not join on-chip RAM and CS1 indices"""
    return runs([x for x in items if x[0] < 0xC000], key) + runs([x for x in items if x[0] >= 0xC000], key)


def runs(items, key):
    """Group consecutive indices whose key() matches into (start, end, [values])."""
    out = []
    for i, v in items:
        if out and i == out[-1][1] + 1 and key(out[-1][2][-1]) == key(v):
            out[-1][1] = i; out[-1][2].append(v)
        else:
            out.append([i, i, [v]])
    return out


class Run:
    def __init__(self, path, argv, skip, log):
        self.car = dcar.DensoCar(path, argv, log=log)
        self.cpu = self.car.cpu
        self.cpu.maps_on(skip, cap=1 << 18)
        self.first = {}
        self.phases = []
        self.dumps = {}
        self.answers = []
        self._xc = None

    def mark(self, name, seconds, i0):
        m = self.cpu._maps[0]
        xc = m.xc
        for i in range(F // 2):
            if xc[i] and i not in self.first: self.first[i] = name
        self.phases.append((name, seconds, self.cpu.icount - i0))

    def run_s(self, s, each=None):
        n = int(s * HZ); i0 = self.cpu.icount; step = HZ // 1000      # 1 ms
        while self.cpu.icount - i0 < n:
            if each: each((self.cpu.icount - i0) / HZ)
            self.car.run(step)

    def dump(self, tag):
        self.dumps['ram_%s.bin' % tag] = bytes(self.car.busm.ram)
        self.dumps['cs1_%s.bin' % tag] = bytes(self.car.busm.extra[0x400000][:0x40000])

    def ask(self, req):
        """one ISO-TP request, physical address; the answer bytes or None"""
        v8 = self.car.program.startswith('BH10')
        ch, ident, ext = (0, 0x18DA10F1, 1) if v8 else (1, 0x7E0, 0)
        rsp = 0x18DAF110 if v8 else 0x7E8
        self.cpu.can_push(ch, ident, ext, (bytes([len(req)]) + bytes(req)).ljust(8, b'\0'))
        total = None; data = b''
        for _ in range(300):
            self.car._run(HZ // 1000)
            for c in range(2):
                while True:
                    f = self.cpu.can_pop(c)
                    if f is None: break
                    if f[0] != rsp or not f[2]: continue
                    d = f[2]; k = d[0] >> 4
                    if k == 0:
                        data = d[1:1 + (d[0] & 15)]
                        if not (len(data) >= 3 and data[0] == 0x7F and data[2] == 0x78): total = len(data)
                    elif k == 1:
                        total = ((d[0] & 15) << 8) | d[1]; data = d[2:]
                        self.cpu.can_push(ch, ident, ext, bytes.fromhex('3000000000000000'))
                    elif k == 2: data += d[1:]
            if total is not None and len(data) >= total: return bytes(data[:total])
        return None


def export(path, argv, outdir, keyon=2.0, sweep=8.0, log=print, skip=()):
    r = Run(path, argv, skip, log)
    cpu = r.cpu; prog = NAMES.get(r.car.program, r.car.program)
    i0 = cpu.icount; r.run_s(0.5); r.mark('boot', 0.5, i0)
    i0 = cpu.icount; r.run_s(keyon); r.mark('keyon', keyon, i0); r.dump('keyon')
    board = r.car.busm.board
    base = dict(board.analog)

    def move(t):
        if int(t * 1000) % 5: return                       # every 5 ms
        for a in range(32):
            p = 1.5 + 0.1 * a
            x = (t / p + a / 7.0) % 1.0
            board.analog[a] = int(100 + 800 * (2 * x if x < 0.5 else 2 - 2 * x))
    i0 = cpu.icount; r.run_s(sweep, move); r.mark('sweep', sweep, i0); r.dump('sweep')
    board.analog.clear(); board.analog.update(base)
    i0 = cpu.icount
    reqs = [[0x01, p] for p in range(0x00, 0xA1)] + [[0x09, p] for p in range(0, 0x0B)] + \
           [[0x22, 0xF1, d] for d in range(0x80, 0xB1)]
    for q in reqs:
        a = r.ask(q)
        if a and a[0] != 0x7F: r.answers.append((bytes(q).hex(), a.hex()))
    r.mark('diag', (cpu.icount - i0) / HZ, i0)
    maps = cpu.maps_off()

    d = os.path.join(outdir, prog); os.makedirs(d, exist_ok=True)
    xc = maps['xc']
    with open(os.path.join(d, 'exec_counts.bin'), 'wb') as f:
        f.write(struct.pack('<%dI' % (F // 2), *xc))
    ex = [(i, (xc[i], r.first.get(i, ''))) for i in range(F // 2) if xc[i]]
    with open(os.path.join(d, 'exec.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['start', 'end', 'halfwords', 'max_count', 'first_phase'])
        for s, e, vs in runs(ex, lambda v: v[1]):
            w.writerow(['0x%06X' % (2 * s), '0x%06X' % (2 * e + 1), e - s + 1, max(v[0] for v in vs), vs[0][1]])
    fc, fpc = maps['fc'], maps['fpc']
    fr = [(i, (fc[i], fpc[i])) for i in range(F) if fc[i]]
    with open(os.path.join(d, 'flash_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['offset', 'end', 'reads', 'last_pc'])
        for s, e, vs in runs(fr, lambda v: v[1]):
            w.writerow(['0x%06X' % s, '0x%06X' % e, max(v[0] for v in vs), '0x%06X' % vs[0][1]])
    wc, wf, wl = maps['wc'], maps['wf'], maps['wl']
    wr = [(i, (wc[i], wf[i], wl[i])) for i in range(R) if wc[i]]
    with open(os.path.join(d, 'ram_writes.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'writes', 'first_pc', 'last_pc'])
        for s, e, vs in runs_split(wr, lambda v: (v[1], v[2])):
            w.writerow(['0x%08X' % raddr(s), '0x%08X' % raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1], '0x%06X' % vs[0][2]])
    rc, rp = maps['rc'], maps['rp']
    rr = [(i, (rc[i], rp[i])) for i in range(R) if rc[i]]
    with open(os.path.join(d, 'ram_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'reads', 'last_pc'])
        for s, e, vs in runs_split(rr, lambda v: v[1]):
            w.writerow(['0x%08X' % raddr(s), '0x%08X' % raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1]])
    with open(os.path.join(d, 'registers.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pc', 'addr', 'size', 'dir', 'count', 'first_value', 'last_value'])
        for (pc, a, n, dr), (c, v0, v1) in sorted(maps['io'].items(), key=lambda kv: (kv[0][1], kv[0][0])):
            w.writerow(['0x%06X' % pc, '0x%08X' % a, n, dr, c, '0x%X' % v0, '0x%X' % v1])
    for k, b in r.dumps.items():
        with open(os.path.join(d, k), 'wb') as f: f.write(b)
    by_pc = collections.Counter(v[1] for _, v in fr)
    scanners = [pc for pc, n in by_pc.items() if n >= 0x20000]
    with open(os.path.join(d, 'README.txt'), 'w', newline='\n') as f:
        f.write('%s  image %s\n' % (prog, path))
        f.write('made by denso/trace_export.py (emulators\\me7); bench as in denso/dcar.py, board %s\n' % (' '.join(argv) or '(defaults)'))
        f.write('EMULATED: nothing here was read from a car. Key on, engine off (no crank / cam signal).\n')
        f.write('phases (name, seconds, instructions):\n')
        for p in r.phases: f.write('  %-6s %6.2f %d\n' % p)
        f.write('executed: %d halfwords (%d KB of code) in %d runs\n' % (len(ex), len(ex) * 2 // 1024, len(runs(ex, lambda v: v[1]))))
        f.write('register / CS1 access sites: %d (lost to a full table: %d)\n' % (len(maps['io']), maps['lost']))
        f.write('resets: %s\n' % (r.car.busm.resets[:5],))
        if skip: f.write('flash_reads.csv leaves out the reads of %s (a loop that reads most of the image: '
                         'the flash checksum)\n' % ', '.join('0x%06X' % p for p in skip))
        f.write('diag answers (request -> answer, hex), positive only:\n')
        for q, a in r.answers: f.write('  %s -> %s\n' % (q, a))
        f.write(__doc__.split('OUTDIR/<program>/ gets:')[1].split('These are emulated')[0])
    log('%s: %d halfwords executed, %d flash bytes read, %d RAM bytes written, %d register sites, %d diag answers'
        % (prog, len(ex), len(fr), len(wr), len(maps['io']), len(r.answers)))
    return prog, scanners


def main():
    a = sys.argv[1:]
    keyon, sweep = 2.0, 8.0
    if '--keyon' in a: i = a.index('--keyon'); keyon = float(a[i + 1]); del a[i:i + 2]
    if '--sweep' in a: i = a.index('--sweep'); sweep = float(a[i + 1]); del a[i:i + 2]
    out, imgs = a[0], a[1:] or list(IMAGES)
    for p in imgs:
        path, argv = IMAGES[p] if p in IMAGES else (p, [])
        skip = []
        for _ in range(4):                 # a checksum loop read most of the image: run again without it
            prog, scan = export(path, argv, out, keyon, sweep, skip=skip)
            if not scan: break
            skip += scan
            print('%s: leaving out the whole-image reader(s) %s and running again' % (prog, ', '.join('0x%06X' % x for x in skip)))


if __name__ == '__main__':
    main()
