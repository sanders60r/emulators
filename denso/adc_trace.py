"""Which RAM words follow each analog input (A/D channel), on the emulated Denso ECUs.

    python denso/adc_trace.py OUTROOT KEY [KEY ...]      KEY: v8 si6 b1 (SH7058) a2 e3 t3 (SH72543R)

Writes OUTROOT/<program>/adc_map/. Two passes, each from power-on with key on, engine off:
  const   every channel n held at its own count (SH7058, 10-bit: 0x100 + n*0x18, so AN31 stays
          under 1024; SH72543R, 12-bit: 0x100 + n*0x20), run 3 s, RAM dumped (ram_const.bin);
          RAM words equal to a channel's count (as stored, left-aligned, or as volts) are listed;
          most are chance equalities: follows_in_ramp = yes marks the ones the ramp pass confirms
  ramp    one channel at a time (others held as in const): channel n goes c_n -> 90 % -> 10 % ->
          c_n of full scale as a triangle over 3 s, RAM sampled every 20 ms. A word follows the
          channel when its value tracks the input (Pearson or rank correlation >= 0.97 at the best
          lag 0-300 ms) in that slot. The linear fit (value = slope * count + offset) is the
          scaling when it is linear; otherwise 5 points of the curve are given (a table lookup).
          The PCs that last / first wrote the word during the ramp pass are the code that makes it.
Files: adc_map.csv (the summary), const_matches.csv, ram_const.bin / cs1_const.bin, ram_ramp_end.bin,
ram_writes.csv, ram_reads.csv, registers.csv (trace_export.py format, ramp pass), README.txt.
Emulated: nothing here was read from a car.
"""
import csv
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dcar, dcar2a, sh7254, trace_export as T

ARCH = T.ARCH
IMG2A = {
    'a2': ARCH + '/SI6T_13A200_030_Y283_352_US_PS/Randy Stage 3 Tune FLASH.bin',
    'e3': ARCH + '/V_E6T30_70_3E10/3.0_t6_ori.bin',
    't3': ARCH + '/SI6T_13T300_Y283_352_EU_350H/Copy of V60_Polestar_ori.bin',
}
SAMPLE_MS, SLOT_S, LAGS = 20, 3.0, 16


class Target:
    """one ECU: run(seconds), ram() bytes, raddr(index), board, channels, bits"""
    def __init__(self, key, log=print):
        self.key = key
        if key in IMG2A:
            self.car = dcar2a.DensoCar2A(IMG2A[key], log=log)
            self.board = self.car.board; self.hz = dcar2a.CPU_HZ
            self.chans = list(range(28)) + list(range(40, 49)); self.bits = 12
            self.base = lambda n: 0x100 + n * 0x20
            self.program = self.car.program
            self.cpu = self.car.cpu
        else:
            path, argv = T.IMAGES[key]
            self.car = dcar.DensoCar(path, argv, log=log)
            self.board = self.car.busm.board; self.hz = dcar.CPU_HZ
            self.chans = list(range(32)); self.bits = 10
            self.base = lambda n: 0x100 + n * 0x18
            self.program = T.NAMES.get(self.car.program, self.car.program)
            self.cpu = self.car.cpu
        self.argv = '' if key in IMG2A else ' '.join(T.IMAGES[key][1])
        self.fs = (1 << self.bits) - 1

    def run(self, s):
        step = self.hz // 1000
        for _ in range(int(round(s * 1000))): self.car.run(step)

    def ram(self):
        if self.key in IMG2A: return bytes(self.car.chip.bus.ram)
        return bytes(self.car.busm.ram) + bytes(self.car.busm.extra[0x400000][:0x40000])

    def raddr(self, i):
        return sh7254.RAM0 + i if self.key in IMG2A else T.raddr(i)

    def split(self):
        """ram() index ranges that are separate memories"""
        return [(0, 0x20000)] if self.key in IMG2A else [(0, 0xC000), (0xC000, 0xC000 + 0x40000)]


def views(buf):
    """(name, size, byte offsets, values 2-D) for the interpretations of a (samples, bytes) array; only
    the words with a byte that changed across the samples"""
    out = []
    n = buf.shape[1] // 4 * 4
    b = np.ascontiguousarray(buf[:, :n])
    ch = (b != b[0]).any(axis=0)
    for name, sz, dt in (('float', 4, '>f4'), ('u16', 2, '>u2'), ('s16', 2, '>i2'), ('u8', 1, '>u1')):
        sel = np.nonzero(ch.reshape(-1, sz).any(axis=1))[0]
        if name == 'u8' and buf.shape[0] == 1 or buf.shape[0] == 1: sel = np.arange(n // sz)
        v = b.view(dt)[:, sel].astype(np.float64)
        if name == 'float':
            v[~np.isfinite(v) | (np.abs(v) > 1e9)] = np.nan
        out.append((name, sz, sel * sz, v))
    return out


def rank(a):
    return np.argsort(np.argsort(a, axis=0), axis=0).astype(np.float64)


def corr(x, Y):
    """Pearson r of vector x with each column of Y (nan where a column is constant)"""
    x = x - x.mean(); Yc = Y - Y.mean(axis=0)
    d = np.sqrt((x * x).sum() * (Yc * Yc).sum(axis=0))
    with np.errstate(invalid='ignore', divide='ignore'):
        return (x @ Yc) / d


def follow(inp, S):
    """columns of S (samples x words) that follow inp: [(col, lag, pearson, spearman)]"""
    ok = np.isfinite(S).all(axis=0) & (np.nanstd(S, axis=0) > 0)
    cols = np.nonzero(ok)[0]
    if not len(cols): return []
    best = {}
    for lag in range(LAGS):
        x = inp[:len(inp) - lag]; Y = S[lag:, cols]
        rp = corr(x, Y); rs = corr(rank(x[:, None])[:, 0], rank(Y))
        sc = np.fmax(np.abs(np.nan_to_num(rp)), np.abs(np.nan_to_num(rs)))
        for j in np.nonzero(sc >= 0.97)[0]:
            c = cols[j]
            if c not in best or sc[j] > best[c][3]: best[c] = (lag, rp[j], rs[j], sc[j])
    return [(c, v[0], v[1], v[2]) for c, v in best.items()]


def triangle(c, fs, t):
    """c -> 0.9 fs -> 0.1 fs -> c over SLOT_S"""
    hi, lo = 0.9 * fs, 0.1 * fs; u = t / SLOT_S
    pts = [(0, c), (0.25, hi), (0.75, lo), (1.0, c)]
    for (u0, v0), (u1, v1) in zip(pts, pts[1:]):
        if u <= u1: return int(round(v0 + (v1 - v0) * (u - u0) / (u1 - u0)))
    return c


def main():
    out = sys.argv[1]
    for key in sys.argv[2:]: trace(key, out)


def trace(key, outroot, log=print):
    # pass 1: constants
    t = Target(key, log=lambda *a: None)
    for n in t.chans: t.board.analog[n] = t.base(n)
    t.run(3.0)
    const = t.ram()
    prog = t.program
    d = os.path.join(outroot, prog, 'adc_map'); os.makedirs(d, exist_ok=True)
    if key in IMG2A:
        open(os.path.join(d, 'ram_const.bin'), 'wb').write(const)
    else:
        open(os.path.join(d, 'ram_const.bin'), 'wb').write(const[:0xC000])
        open(os.path.join(d, 'cs1_const.bin'), 'wb').write(const[0xC000:])
    cb = np.frombuffer(const, np.uint8)[None, :]
    matches = []
    sh = 16 - t.bits
    for name, sz, offs, vals in views(cb):
        v = vals[0]
        for n in t.chans:
            c = t.base(n)
            forms = {'count': c, 'count left-aligned': c << sh, 'volts': c * 5.0 / t.fs} if name == 'float' else \
                    {'count': c, 'count left-aligned': c << sh}
            for form, want in forms.items():
                if name == 'u8' and want > 255: continue
                tol = abs(want) * 0.002 + (1e-6 if name == 'float' else 0)
                for j in np.nonzero(np.abs(v - want) <= tol)[0]:
                    matches.append((n, '0x%08X' % t.raddr(int(offs[j])), name, form, v[j]))
    with open(os.path.join(d, 'const_matches.csv'), 'w', newline='') as f:
        pass
    log('%s const: %d RAM words equal a channel count' % (prog, len(matches)))

    rawu16 = {int(m[1], 16) for m in matches if m[2] == 'u16'}

    # pass 2: one channel at a time
    t = Target(key, log=lambda *a: None)
    for n in t.chans: t.board.analog[n] = t.base(n)
    t.run(3.0)
    t.cpu.maps_on((), cap=1 << 18)
    rows = []
    nsamp = int(SLOT_S * 1000 / SAMPLE_MS)
    for n in t.chans[:int(os.environ.get('ADC_MAXCH', '99'))]:
        inp = np.zeros(nsamp); S = np.zeros((nsamp, len(const)), np.uint8)
        for k in range(nsamp):
            t.board.analog[n] = triangle(t.base(n), t.fs, k * SAMPLE_MS / 1000.0)
            inp[k] = t.board.analog[n]
            t.run(SAMPLE_MS / 1000.0)
            S[k] = np.frombuffer(t.ram(), np.uint8)
        t.board.analog[n] = t.base(n)
        t.run(0.3)
        hits = {}
        for lo, hi in t.split():
            for name, sz, offs, vals in views(S[:, lo:hi]):
                for c, lag, rp, rs in follow(inp, vals):
                    a = lo + int(offs[c])
                    if name == 'float':      # a real float: no denormals, and not a pair of
                        # u16 counts (its upper half constant and equal to a channel's count in the const pass)
                        y = vals[:, c]
                        if not np.all((y == 0) | (np.abs(y) > 1e-30)): continue
                        if not (S[:, a:a + 2] != S[0, a:a + 2]).any() and t.raddr(a) in rawu16: continue   # two u16 counts
                    if any(a2 <= a < a2 + s2 for a2, (s2, *_rest) in hits.items()): continue   # inside a wider hit
                    hits[a] = (sz, name, lag, rp, rs, vals[:, c])
        for a, (sz, name, lag, rp, rs, y) in sorted(hits.items()):
            x = inp[:len(inp) - lag]; yy = y[lag:]
            A = np.vstack([x, np.ones_like(x)]).T
            (sl, of), res, *_ = np.linalg.lstsq(A, yy, rcond=None)
            lin = abs(rp) >= 0.999
            pts = ''
            if not lin:
                o = np.argsort(x); xs, ys = x[o], yy[o]
                q = [int(len(xs) * f) for f in (0, 0.25, 0.5, 0.75, 0.999)]
                pts = ' '.join('%d:%.6g' % (xs[i], ys[i]) for i in q)
            rows.append(['AN%d' % n, '0x%08X' % t.raddr(a), name, sz, lag * SAMPLE_MS, '%.4f' % rp, '%.4f' % rs,
                         'linear' if lin else 'curve', '%.6g' % sl if lin else '', '%.6g' % of if lin else '', pts])
        log('%s AN%d: %d RAM words follow it' % (prog, n, len(hits)))
    maps = t.cpu.maps_off()
    ramp_end = t.ram()
    open(os.path.join(d, 'ram_ramp_end.bin'), 'wb').write(ramp_end if key in IMG2A else ramp_end[:0xC000])
    if key not in IMG2A: open(os.path.join(d, 'cs1_ramp_end.bin'), 'wb').write(ramp_end[0xC000:])
    wl, wf, wc = maps['wl'], maps['wf'], maps['wc']
    idx = {}
    for lo, hi in t.split():
        for i in range(lo, hi): idx[t.raddr(i)] = i
    with open(os.path.join(d, 'adc_map.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['channel', 'addr', 'type', 'bytes', 'lag_ms', 'pearson', 'spearman', 'shape', 'slope_per_count',
                    'offset', 'curve_points_count_value', 'writes', 'first_writer_pc', 'last_writer_pc', 'raw_copy'])
        cm = {(m[0], m[1]) for m in matches}
        for r in rows:
            i = idx[int(r[1], 16)]
            raw = 'yes' if (int(r[0][2:]), r[1]) in cm else ''
            w.writerow(r + [wc[i], '0x%06X' % wf[i] if wc[i] else '', '0x%06X' % wl[i] if wc[i] else '', raw])
    found = {(r[0], r[1]) for r in rows}
    with open(os.path.join(d, 'const_matches.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['channel', 'addr', 'type', 'form', 'value', 'follows_in_ramp'])
        for m in sorted(matches, key=lambda m: (m[0], m[1])):
            w.writerow(['AN%d' % m[0], m[1], m[2], m[3], '%g' % m[4], 'yes' if ('AN%d' % m[0], m[1]) in found else ''])
    R = len(const)
    wr = [(i, (wc[i], wf[i], wl[i])) for i in range(R) if wc[i]]
    rr = [(i, (maps['rc'][i], maps['rp'][i])) for i in range(R) if maps['rc'][i]]
    sp = T.runs_split if key not in IMG2A else T.runs
    with open(os.path.join(d, 'ram_writes.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'writes', 'first_pc', 'last_pc'])
        for s, e, vs in sp(wr, lambda v: (v[1], v[2])):
            w.writerow(['0x%08X' % t.raddr(s), '0x%08X' % t.raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1], '0x%06X' % vs[0][2]])
    with open(os.path.join(d, 'ram_reads.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['addr', 'end', 'reads', 'last_pc'])
        for s, e, vs in sp(rr, lambda v: v[1]):
            w.writerow(['0x%08X' % t.raddr(s), '0x%08X' % t.raddr(e), max(v[0] for v in vs), '0x%06X' % vs[0][1]])
    with open(os.path.join(d, 'registers.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['pc', 'addr', 'size', 'dir', 'count', 'first_value', 'last_value'])
        for k, v in sorted(maps['io'].items(), key=lambda kv: (kv[0][1], kv[0][0])):
            pc, a, sd = k[0], k[1], k[2] if len(k) == 3 else None
            if sd is None: n_, dr = k[2], k[3]
            else: n_, dr = sd & 0xFF, 'W' if sd & 0x100 else 'R'
            w.writerow(['0x%06X' % pc, '0x%08X' % a, n_, dr, v[0], '0x%X' % v[1], '0x%X' % v[2]])
    with open(os.path.join(d, 'README.txt'), 'w', newline='\n') as f:
        f.write('%s  A/D channel map (denso/adc_trace.py, emulators\\me7)  board %s\n' % (prog, t.argv or '(defaults)'))
        f.write('EMULATED: nothing here was read from a car. Key on, engine off.\n')
        f.write('channels %s, %d-bit; const counts: %s\n' % (
            ' '.join('AN%d' % n for n in t.chans), t.bits, ' '.join('AN%d=0x%X' % (n, t.base(n)) for n in t.chans)))
        f.write('ramp: %.1f s per channel, samples every %d ms, lag searched 0-%d ms\n' % (SLOT_S, SAMPLE_MS, (LAGS - 1) * SAMPLE_MS))
        f.write('adc_map.csv: %d rows (channel, RAM word) for %d channels\n' % (len(rows), len({r[0] for r in rows})))
        f.write('A word that follows more than one channel (e.g. a sum, or a value both channels feed) is listed under each.\n')
        f.write(__doc__.split('Files:')[1])
    log('%s: adc_map.csv %d rows' % (prog, len(rows)))


if __name__ == '__main__':
    main()
