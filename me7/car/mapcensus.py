"""Map census (list item 4): which calibration bytes the running ECU really reads.

The C core keeps a per-byte read map of the flash (cpu_rmap): read count, the pc of the last
read and the two return addresses on the system stack. Running the virtual car through key-on,
crank, idle, cruise and a WOT pull and laying an XDF over that map gives:

  - objects in the definition that the code never read (wrong address, or a function the
    scenarios do not reach),
  - objects only partly read (wrong size or orientation, or a cell range the run never reached),
  - calibration the code reads that no object covers: undefined maps, with the code that read
    them and the inline record header (ME7 Volvo maps/curves carry their point counts inline).

    python car/mapcensus.py BIN XDF [--out report.txt] [--csv reads.csv]
"""
import sys, os, re, ctypes, argparse, collections
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine, Vehicle

CAL = [(0x10000, 0x20000), (0x20000, 0x28000)]      # calibration pages to report on (50-series 1 MB layout)


def _lib():
    L = fastemu._load()
    L.cpu_rmap.argtypes = [ctypes.c_void_p, ctypes.c_int]
    L.cpu_rmap_cnt.argtypes = [ctypes.c_void_p]; L.cpu_rmap_cnt.restype = ctypes.POINTER(ctypes.c_uint8)
    L.cpu_rmap_pc.argtypes = [ctypes.c_void_p]; L.cpu_rmap_pc.restype = ctypes.POINTER(ctypes.c_uint32)
    L.cpu_rmap_ignore.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    return L


def bulk_readers(cnt, pcs, min_run=256):
    """Reader pcs that read long contiguous stretches (checksums, memory tests): not map lookups."""
    by = collections.defaultdict(list)
    for lo, hi in CAL:
        for k in range(lo, hi):
            if cnt[k]: by[pcs[3 * k]].append(k)
    out = []
    for pc, al in by.items():
        best = cur = 1
        for i in range(1, len(al)):
            cur = cur + 1 if al[i] - al[i - 1] == 1 else 1; best = max(best, cur)
        if best >= min_run: out.append(pc)
    return out


def census(flash, wot=True, log=print, ignore=()):
    """Run the scenarios; return (count[0x100000], pcs[0x100000][3]) as Python sequences.
    Reads by pcs within +-0x40 of an `ignore` pc are left out."""
    L = _lib()
    c = Car(flash); e = c.e
    L.cpu_rmap_ignore(e.cpu.h, 0, 0)
    for pc in ignore: L.cpu_rmap_ignore(e.cpu.h, pc - 0x40, pc + 0x40)
    L.cpu_rmap(e.cpu.h, 2)
    eng = Engine(c)
    log('key-on / crank / idle'); c.start(900, hook=eng)
    c.set_pedal(0.2); c.run(4_000_000, hook=eng); c.set_pedal(0.08); c.run(4_000_000, hook=eng)
    if wot:
        veh = Vehicle(c, eng); veh.start(1800)
        log('cruise'); c.set_pedal(0.15); c.run(6_000_000, hook=veh)
        log('WOT pull'); c.set_pedal(0.6)
        while R(e, 0xF410) * 0.25 < 6400 and e.states < 2_000_000_000:
            c.run(400_000, hook=veh)
        log('overrun'); c.set_pedal(0.08); c.run(8_000_000, hook=veh)
    L.cpu_rmap(e.cpu.h, 0)
    n = 0x100000
    cnt = bytes(ctypes.cast(L.cpu_rmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * n)).contents)
    pcs = ctypes.cast(L.cpu_rmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (3 * n))).contents
    pcs = list(pcs)
    return cnt, pcs, e


def _int(v, d=0):
    try: return int(v, 0)
    except Exception: return d


def read_xdf(path):
    """[(title, kind, z_start, z_end, rows, cols, elem_bytes, [(axis, start, end)])]"""
    root = ET.parse(path).getroot(); out = []
    for t in root.iter():
        if t.tag not in ('XDFTABLE', 'XDFCONSTANT'): continue
        title = (t.findtext('title') or '').strip()
        if t.tag == 'XDFCONSTANT':
            ed = t.find('EMBEDDEDDATA')
            if ed is None: continue
            a = _int(ed.get('mmedaddress', '')); b = max(1, _int(ed.get('mmedelementsizebits', '8')) // 8)
            if a: out.append((title, 'const', a, a + b, 1, 1, b, []))
            continue
        z = None; axes = []
        for ax in t.findall('XDFAXIS'):
            ed = ax.find('EMBEDDEDDATA')
            if ed is None: continue
            a = _int(ed.get('mmedaddress', ''))
            b = max(1, _int(ed.get('mmedelementsizebits', '8')) // 8)
            if ax.get('id') == 'z':
                rows = _int(ed.get('mmedrowcount', '1'), 1) or 1; cols = _int(ed.get('mmedcolcount', '1'), 1) or 1
                if a: z = (a, rows, cols, b)
            else:
                n = _int(ax.findtext('indexcount') or '1', 1)
                if a: axes.append((ax.get('id'), a, a + n * b))
        if z:
            a, rows, cols, b = z
            out.append((title, 'table', a, a + rows * cols * b, rows, cols, b, axes))
    return out


def in_cal(a): return any(lo <= a < hi for lo, hi in CAL)


def clusters(cnt, covered, gap=2):
    """Runs of read calibration bytes not covered by any object."""
    runs = []; cur = None
    for lo, hi in CAL:
        for a in range(lo, hi):
            if cnt[a] and not covered[a]:
                if cur and a - cur[1] <= gap: cur[1] = a + 1
                else:
                    cur = [a, a + 1]; runs.append(cur)
    return runs


def header_guess(flash, start):
    """ME7 Volvo record guess for an undefined read run: look a few bytes back for an inline
    count byte (curve) or count pair (map) whose size fits."""
    for back in range(1, 5):
        h = start - back
        if h < 0: break
        nx, ny = flash[h], flash[h + 1] if back >= 2 else 0
        if back == 1 and 2 <= nx <= 32: return 'curve? %d points, count byte at 0x%05X' % (nx, h)
        if back == 2 and 2 <= nx <= 32 and 2 <= ny <= 32: return 'map? %dx%d, counts at 0x%05X' % (nx, ny, h)
    return ''


def report(flash, xdf, cnt, pcs):
    objs = read_xdf(xdf)
    covered = bytearray(0x100000)
    lines = []; never = []; partial = []; okn = 0
    for title, kind, a, b, rows, cols, eb, axes in objs:
        spans = [(a, b)] + [(s, t) for _, s, t in axes]
        for s, t in spans:
            for k in range(max(0, s), min(0x100000, t)): covered[k] = 1
        if not in_cal(a): continue
        r = sum(1 for k in range(a, b) if cnt[k]); n = b - a
        if r == 0: never.append((a, title, kind, rows, cols))
        elif r < n and kind == 'table': partial.append((a, title, rows, cols, r, n))
        else: okn += 1
    runs = clusters(cnt, covered)
    used = sum(1 for lo, hi in CAL for k in range(lo, hi) if cnt[k])
    lines.append('XDF: %s (%d objects)' % (os.path.basename(xdf), len(objs)))
    lines.append('Calibration bytes read in the run: %d; covered by the XDF: %d; not covered: %d in %d runs'
                 % (used, used - sum(r[1] - r[0] for r in runs), sum(r[1] - r[0] for r in runs), len(runs)))
    lines.append('Objects read fully: %d, partly: %d, never: %d' % (okn, len(partial), len(never)))
    lines.append('')
    lines.append('== Undefined calibration the code reads (largest first) ==')
    lines.append('start    bytes  reads  last reader pc / caller / caller2       guess')
    for s, t in sorted(runs, key=lambda r: -(r[1] - r[0]))[:150]:
        k = max(range(s, t), key=lambda x: cnt[x])
        p = pcs[3 * k: 3 * k + 3]
        callers = '%05X / %s / %s' % (p[0], _ret(p[1]), _ret(p[2]))
        lines.append('0x%05X %5d %6d  %-34s %s' % (s, t - s, max(cnt[s:t]), callers, header_guess(flash, s)))
    lines.append('')
    lines.append('== Objects never read in the run ==')
    for a, title, kind, rows, cols in sorted(never):
        lines.append('0x%05X  %-6s %3dx%-3d %s' % (a, kind, rows, cols, title))
    lines.append('')
    lines.append('== Tables only partly read ==')
    for a, title, rows, cols, r, n in sorted(partial):
        lines.append('0x%05X  %3dx%-3d %4d of %4d bytes  %s' % (a, rows, cols, r, n, title))
    return '\n'.join(lines), runs, never, partial


def _ret(v):
    """system-stack pair (CSP << 16 | IP) -> 24-bit code address"""
    seg, ip = v >> 16, v & 0xFFFF
    return '%02X:%04X' % (seg & 0xFF, ip) if v else '-'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bin'); ap.add_argument('xdf'); ap.add_argument('--out'); ap.add_argument('--csv')
    ap.add_argument('--no-wot', action='store_true')
    a = ap.parse_args()
    flash = open(a.bin, 'rb').read()
    cnt, pcs, e = census(flash, wot=not a.no_wot)
    bulk = bulk_readers(cnt, pcs)
    if bulk:
        print('bulk readers (checksums / tests), run again without them:', ' '.join('%05X' % p for p in bulk))
        cnt, pcs, e = census(flash, wot=not a.no_wot, ignore=bulk)
    txt, runs, never, partial = report(flash, a.xdf, cnt, pcs)
    print(txt[:6000])
    if a.out: open(a.out, 'w').write(txt + '\n')
    if a.csv:
        with open(a.csv, 'w') as f:
            f.write('address,reads,pc,caller,caller2\n')
            for lo, hi in CAL:
                for k in range(lo, hi):
                    if cnt[k]: f.write('0x%05X,%d,0x%05X,%s,%s\n' % (k, cnt[k], pcs[3 * k], _ret(pcs[3 * k + 1]), _ret(pcs[3 * k + 2])))
