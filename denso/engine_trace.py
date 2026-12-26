"""Running-engine traces of the Denso programs: crank and cam signals into the timer inputs, in the
trace_export.py format. SH7058 (BH10, 1E10, 1B10): engine.py into the ATU-II; 2 MB SH72543R (13A200,
3E10, 13T300): atu3.py into the ATU-III (crank TIA00, cams TIA01 / TIA02; see trace2a).

    python denso/engine_trace.py OUTROOT KEY [KEY ...]       KEY: v8 si6 b1 a2 e3 t3

Writes OUTROOT/<program>/running/. Phases, after power-on:
  keyon    2 s  key on, engine still
  crank    3 s  250 rpm
  idle     3 s  750 rpm
  rev      3 s  2500 rpm
  diag     OBD mode 01 PIDs 00-A0 asked at 2500 rpm
The wheel: 60-2 crank teeth (rising edge at each tooth start; the ECU's calibration
CCM_CYLID_MISEDGJDG = 2.1 judges the gap) on TI10 and TI0A (the ECU captures TI0A on rising
edges and reads it for the tooth time: engine speed then matches the wheel exactly); cams on
TI9C + TI0B and TI9D + TI0C, CAMS below (4 teeth per 720 degrees, the calibration
CBD_CAMM_CAMNUM = 4; their shape is not known: see README). Analog inputs as the board gives them
(dcar defaults), plus SENSORS below (battery, coolant, air: plausible counts, not a sensor model).
Files as trace_export.py, plus outputs.csv: every compare match / one-shot end of the output
channels (ATU-II channels 1-5, 8, 11; not the PWM channels 6, 7) with the crank angle (0-720)
and the phase. Emulated: nothing here was read from a car.
"""
import collections
import csv
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dcar, engine, trace_export as T

CAMS = [('TI9C TI0B', [0, 30, 180, 210, 360, 390, 540, 570]),
        ('TI9D TI0C', [90, 120, 270, 300, 450, 480, 630, 660])]
PHASES = [('crank', 250, 3.0), ('idle', 750, 3.0), ('rev', 2500, 3.0)]
NE = {'si6': 0xFFFF3C7C, 'b1': 0xFFFF3C7C, 'v8': 0xFFFF28F4}       # Scm_Ne (float, rpm)
TSR = {0x45E: 'TSR1A', 0x460: 'TSR1B', 0x62C: 'TSR2A', 0x62E: 'TSR2B', 0x480: 'TSR3', 0x66A: 'TSR8', 0x5CA: 'TSR11'}


def trace(key, outroot, log=print):
    path, argv = T.IMAGES[key]
    r = T.Run(path, argv, (), log=lambda *a: None)
    cpu = r.cpu; car = r.car; prog = T.NAMES.get(car.program, car.program)
    i0 = cpu.icount; r.run_s(0.5); r.mark('boot', 0.5, i0)
    i0 = cpu.icount; r.run_s(2.0); r.mark('keyon', 2.0, i0); r.dump('keyon')
    e = engine.Engine(car); e.wheel(60, 2); e.route('TI10 TI0A', CAMS)
    h = cpu.hw; marks = [(0, 'keyon')]; ne = []
    for name, rpm, s in PHASES:
        e.rpm(rpm); marks.append((h.olog_n, name))
        i0 = cpu.icount; r.run_s(s); r.mark(name, s, i0); r.dump(name)
        v = struct.unpack('>f', bytes(car.busm.ram[NE[key] - 0xFFFF0000:NE[key] - 0xFFFF0000 + 4]))[0]
        ne.append((name, rpm, v, list(h.eng_edges)))
    i0 = cpu.icount
    for p in range(0x00, 0xA1):
        a = r.ask([0x01, p])
        if a and a[0] != 0x7F: r.answers.append((bytes([1, p]).hex(), a.hex()))
    r.mark('diag', (cpu.icount - i0) / T.HZ, i0)
    outs = e.outputs()
    taken = {v: h.taken[v] for v in range(256) if h.taken[v]}
    maps = cpu.maps_off()
    d = os.path.join(outroot, prog, 'running'); os.makedirs(d, exist_ok=True)
    write_maps(r, maps, d)
    with open(os.path.join(d, 'outputs.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pclk_time', 'phase', 'tsr', 'tsr_name', 'bit', 'crank_deg'])
        k = 0
        for i, (t, tsr, bit, deg) in enumerate(outs):
            while k + 1 < len(marks) and i >= marks[k + 1][0]: k += 1
            w.writerow([t, marks[k][1], '0x%03X' % tsr, TSR.get(tsr, '?'), bit, '%.1f' % deg])
    oc = collections.Counter((TSR.get(t, hex(t)), b) for _, t, b, _ in outs)
    with open(os.path.join(d, 'README.txt'), 'w', newline='\n') as f:
        f.write('%s  image %s\n' % (prog, path))
        f.write('made by denso/engine_trace.py (emulators\\me7); bench as in denso/dcar.py, board %s\n' % (' '.join(argv) or '(defaults)'))
        f.write('EMULATED: nothing here was read from a car. The engine is a wheel turning at set speeds (no\n'
                'combustion, no load): crank 60-2 on TI10 + TI0A, cams as below.\n')
        f.write('cams: %s\n' % CAMS)
        f.write('phases (name, seconds, instructions):\n')
        for p in r.phases: f.write('  %-6s %6.2f %d\n' % p)
        f.write('engine speed the ECU computed (Scm_Ne at 0x%08X) at the end of each phase:\n' % NE[key])
        for name, rpm, v, ed in ne: f.write('  %-6s wheel %5d rpm  ECU %.1f  (edges so far crank, cam1, cam2: %s)\n' % (name, rpm, v, ed[:3]))
        f.write('interrupts taken, by vector: %s\n' % taken)
        f.write('output compare matches (channel, bit: count), whole run: %s\n' % dict(oc.most_common()))
        f.write('diag answers (request -> answer, hex), positive only, at 2500 rpm:\n')
        for q, a in r.answers: f.write('  %s -> %s\n' % (q, a))
        doc = T.__doc__.split('OUTDIR/<program>/ gets:')[1].split('These are emulated')[0]
        doc = doc[:doc.index('  flash_reads.csv')] + doc[doc.index('  ram_writes.csv'):]       # no flash map here
        f.write(doc.replace(
            'ram_keyon.bin       on-chip RAM (48 KB, 0xFFFF0000) at the end of keyon\n  ram_sweep.bin       the same at the end of sweep (inputs moving; engine still off)\n  cs1_keyon.bin, cs1_sweep.bin   CS1 RAM 0x400000-0x43FFFF (256 KB)',
            'ram_<phase>.bin     on-chip RAM (48 KB, 0xFFFF0000) at the end of each phase\n  cs1_<phase>.bin     CS1 RAM 0x400000-0x43FFFF (256 KB), the same'))
        f.write('  outputs.csv         pclk_time,phase,tsr,tsr_name,bit,crank_deg: output channel compare matches\n')
    log('%s: %s' % (prog, ne))
    return ne


def write_maps(r, maps, d):
    F, R = T.F, T.R
    xc = maps['xc']
    with open(os.path.join(d, 'exec_counts.bin'), 'wb') as f: f.write(struct.pack('<%dI' % (F // 2), *xc))
    ex = [(i, (xc[i], r.first.get(i, ''))) for i in range(F // 2) if xc[i]]
    with open(os.path.join(d, 'exec.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['start', 'end', 'halfwords', 'max_count', 'first_phase'])
        for s, e, vs in T.runs(ex, lambda v: v[1]):
            w.writerow(['0x%06X' % (2 * s), '0x%06X' % (2 * e + 1), e - s + 1, max(v[0] for v in vs), vs[0][1]])
    wc, wf, wl = maps['wc'], maps['wf'], maps['wl']
    wr = [(i, (wc[i], wf[i], wl[i])) for i in range(R) if wc[i]]
    with open(os.path.join(d, 'ram_writes.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'writes', 'first_pc', 'last_pc'])
        for s, e, vs in T.runs_split(wr, lambda v: (v[1], v[2])):
            w.writerow(['0x%08X' % T.raddr(s), '0x%08X' % T.raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1], '0x%06X' % vs[0][2]])
    rc, rp = maps['rc'], maps['rp']
    rr = [(i, (rc[i], rp[i])) for i in range(R) if rc[i]]
    with open(os.path.join(d, 'ram_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'reads', 'last_pc'])
        for s, e, vs in T.runs_split(rr, lambda v: v[1]):
            w.writerow(['0x%08X' % T.raddr(s), '0x%08X' % T.raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1]])
    with open(os.path.join(d, 'registers.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pc', 'addr', 'size', 'dir', 'count', 'first_value', 'last_value'])
        for (pc, a, n, dr), (c, v0, v1) in sorted(maps['io'].items(), key=lambda kv: (kv[0][1], kv[0][0])):
            w.writerow(['0x%06X' % pc, '0x%08X' % a, n, dr, c, '0x%X' % v0, '0x%X' % v1])
    for k, b in r.dumps.items():
        with open(os.path.join(d, k), 'wb') as f: f.write(b)


# ---------------------------------------------------------------- the 2 MB SH72543R builds
NE2A = {'a2': 0xFFF885E4, 'e3': 0xFFF8990C, 't3': 0xFFF885E4}      # Scm_Ne (DID DA48 / OBD 0C proven)


def trace2a(key, outroot, log=print, phases=PHASES, keyon=2.0):
    """The same phases for a 2 MB build: wheel on the ATU-III (atu3.Wheel: 60-2 crank on TIA00, the
    CAMS on TIA01 / TIA02, as the code sets TIOR1A: crank rising edges, cams both edges). Files as
    trace(), without outputs.csv (timer D, the injection / ignition outputs, is not modelled)."""
    import sh7254
    sys.path.insert(0, os.path.join(HERE, 'names')); import ecu2a
    e = ecu2a.Ecu(key); car = e.car; cpu = car.cpu; bus = car.chip.bus; prog = car.program
    cpu.maps_on((), cap=1 << 18)
    hz = sh7254.ICLK; first = {}; marks = []; dumps = {}; answers = []

    def mark(name, s, i0):
        xc = cpu._maps[0].xc
        for i in range(0x100000):
            if xc[i] and i not in first: first[i] = name
        marks.append((name, s, cpu.icount - i0))

    def run_s(s):
        for _ in range(int(round(s * 1000))): car.run(hz // 1000)

    def ne(): return struct.unpack('>f', car.ram(NE2A[key], 4))[0]
    i0 = cpu.icount; run_s(0.5); mark('boot', 0.5, i0)
    i0 = cpu.icount; run_s(keyon); mark('keyon', keyon, i0); dumps['ram_keyon.bin'] = bytes(bus.ram)
    w = bus.engine.wheel; w.set(60, 2, [c[1] for c in CAMS]); out = []
    for name, rpm, s in phases:
        bus.engine.rpm(rpm)
        i0 = cpu.icount; run_s(s); mark(name, s, i0); dumps['ram_%s.bin' % name] = bytes(bus.ram)
        out.append((name, rpm, ne(), [w.edges_seen[k] for k in range(3)]))
    i0 = cpu.icount
    for p in range(0x00, 0xA1):
        a = e.ask([0x01, p], phys=True)
        if a and a[0] != 0x7F: answers.append((bytes([1, p]).hex(), a.hex()))
    marks.append(('diag', (cpu.icount - i0) / hz, cpu.icount - i0))
    maps = cpu.maps_off()
    taken = dict(sorted(car.chip.taken.items()))
    d = os.path.join(outroot, prog, 'running'); os.makedirs(d, exist_ok=True)
    write_maps2a(maps, first, dumps, d)
    with open(os.path.join(d, 'README.txt'), 'w', newline='\n') as f:
        f.write('%s  image %s\n' % (prog, ecu2a.IMG[key]))
        f.write('made by denso/engine_trace.py trace2a (emulators\\me7); bench as in denso/dcar2a.py (key on: PG8)\n')
        f.write('EMULATED: nothing here was read from a car. The engine is a wheel turning at set speeds (no\n'
                'combustion, no load): crank 60-2 on TIA00 (timer A capture 0 and timer B, the angle clock), cams\n'
                'on TIA01 and TIA02 (timer A captures 1 and 2), atu3.py.\n')
        f.write('cams (toggle angles, 0-720): %s\n' % [c[1] for c in CAMS])
        f.write('phases (name, seconds, instructions):\n')
        for p in marks: f.write('  %-6s %6.2f %d\n' % p)
        f.write('engine speed the ECU computed (Scm_Ne at 0x%08X) at the end of each phase:\n' % NE2A[key])
        for name, rpm, v, ed in out: f.write('  %-6s wheel %5d rpm  ECU %.1f  (edges so far crank, cam1, cam2: %s)\n' % (name, rpm, v, ed))
        f.write('interrupts taken, by vector: %s\n' % taken)
        f.write('timer B events %d, AGCKM pulses %d (TCCLRB %d per cycle, PIMR %d per tooth); timer C compare matches %s\n'
                % (bus.atub.events, bus.atub.agckm, bus.atub.cclr, bus.atub.pim, dict(bus.atuc.matches)))
        f.write('CPU: unknown instructions %d, callback errors %d\n' % (cpu.unknown_ops, len(cpu.cb_errors)))
        f.write('diag answers (request -> answer, hex), positive only, at %d rpm:\n' % phases[-1][1])
        for q, a in answers: f.write('  %s -> %s\n' % (q, a))
        f.write('Files: exec.csv / exec_counts.bin (flash 0x000000-0x1FFFFF), ram_writes.csv, ram_reads.csv\n'
                '(on-chip RAM 0xFFF80000-0xFFF9FFFF), registers.csv, ram_<phase>.bin (128 KB at the end of each phase),\n'
                'as trace_export.py describes them.\n')
    log('%s: %s' % (prog, out))
    return out


def write_maps2a(maps, first, dumps, d):
    FL, RN, R0 = 0x200000, 0x20000, 0xFFF80000
    xc = maps['xc']
    with open(os.path.join(d, 'exec_counts.bin'), 'wb') as f: f.write(struct.pack('<%dI' % (FL // 2), *xc))
    ex = [(i, (xc[i], first.get(i, ''))) for i in range(FL // 2) if xc[i]]
    with open(os.path.join(d, 'exec.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['start', 'end', 'halfwords', 'max_count', 'first_phase'])
        for s, e, vs in T.runs(ex, lambda v: v[1]):
            w.writerow(['0x%06X' % (2 * s), '0x%06X' % (2 * e + 1), e - s + 1, max(v[0] for v in vs), vs[0][1]])
    wc, wf, wl = maps['wc'], maps['wf'], maps['wl']
    wr = [(i, (wc[i], wf[i], wl[i])) for i in range(RN) if wc[i]]
    with open(os.path.join(d, 'ram_writes.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'writes', 'first_pc', 'last_pc'])
        for s, e, vs in T.runs(wr, lambda v: (v[1], v[2])):
            w.writerow(['0x%08X' % (R0 + s), '0x%08X' % (R0 + e), max(v[0] for v in vs), '0x%06X' % vs[0][1], '0x%06X' % vs[0][2]])
    rc, rp = maps['rc'], maps['rp']
    rr = [(i, (rc[i], rp[i])) for i in range(RN) if rc[i]]
    with open(os.path.join(d, 'ram_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'reads', 'last_pc'])
        for s, e, vs in T.runs(rr, lambda v: v[1]):
            w.writerow(['0x%08X' % (R0 + s), '0x%08X' % (R0 + e), max(v[0] for v in vs), '0x%06X' % vs[0][1]])
    with open(os.path.join(d, 'registers.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pc', 'addr', 'size', 'dir', 'count', 'first_value', 'last_value'])
        for (pc, a, sd), (c, v0, v1) in sorted(maps['io'].items(), key=lambda kv: (kv[0][1], kv[0][0])):
            w.writerow(['0x%06X' % pc, '0x%08X' % a, sd & 0xFF, 'w' if sd & 0x100 else 'r', c, '0x%X' % v0, '0x%X' % v1])
    for k, b in dumps.items():
        with open(os.path.join(d, k), 'wb') as f: f.write(b)


if __name__ == '__main__':
    for k in sys.argv[2:]: (trace2a if k in NE2A else trace)(k, sys.argv[1])
