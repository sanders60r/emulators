"""Logging-channel and XDF check on a running engine (40- and 50-series and any catalog software).

One virtual-car run per software: key-on, start and idle, cruise, a WOT pull to 6400 rpm and
overrun, with the C core's RAM write map (cpu_wmap) and flash read map (cpu_rmap) on.

Logging channels: every *_Params.xml in the software's logging-library folder. A channel is
  confirmed    the running code writes it after the start, and its value is plausible
  suspect      written only while the ECU initialises (a constant), or its value is implausible
               for what the name says (rpm, load, pedal, battery, temperatures, pressures)
  not-written  no code write anywhere in the run (wrong address, or a function the run does
               not reach)
XDF: the definition the XDF picker chooses for the bin. Each object is read fully / partly /
never by the running code. For an object never read, a read run of the same size within 0x40
of it that no other object covers is reported as a likely shifted address.

    python car/seriescheck.py [--jobs N] [--out BASE] SW [SW ...]
BASE.md and BASE.csv are written (default out/series_check)."""
import sys, os, re, ctypes, csv, io, contextlib, argparse, glob, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xml.etree.ElementTree as ET
from carsim import *
from engine import Engine, Vehicle
import mapcensus
from paths import FOUNDATION

PICKER = os.path.join(FOUNDATION, 'Sanders_Auto_XDF_Picker')


def lib():
    L = mapcensus._lib()
    L.cpu_wmap.argtypes = [ctypes.c_void_p, ctypes.c_int]
    L.cpu_wmap_cnt.argtypes = [ctypes.c_void_p]; L.cpu_wmap_cnt.restype = ctypes.POINTER(ctypes.c_uint8)
    L.cpu_wmap_pc.argtypes = [ctypes.c_void_p]; L.cpu_wmap_pc.restype = ctypes.POINTER(ctypes.c_uint32)
    return L


def wmap_index(a):
    if 0xE000 <= a < 0x10000: return a
    if 0x300000 <= a < 0x320000: return 0x10000 + a - 0x300000
    if 0x380000 <= a < 0x3A0000: return 0x10000 + a - 0x380000     # the same RAM through its other window
    return None


def channels(sw):
    """[(file, name, address, word, signed, factor, offset, units, desc)] of every logging file."""
    out = []
    folder = os.path.dirname(catalog.X(sw))
    for p in sorted(glob.glob(os.path.join(folder, '*_Params.xml'))):
        root = ET.parse(p).getroot()
        for v in root.iter():
            if not v.tag.endswith('ECUVariable'): continue
            g = {c.tag.split('}')[-1]: (c.text or '').strip() for c in v}
            try:
                out.append((os.path.basename(p), g.get('name', ''), int(g.get('address', '0'), 16),
                            g.get('word', 'false').lower() == 'true', g.get('signed', 'false').lower() == 'true',
                            float(g.get('factor', '1') or 1), float(g.get('offset', '0') or 0),
                            g.get('units', ''), g.get('desc', '')))
            except ValueError:
                pass
    return out


DISASM = os.path.join(FOUNDATION, 'ME7_Disasm')


def lookup_args(flash):
    """Map / curve addresses the code passes to a lookup routine, from the ME7_Disasm build whose
    code_maps.csv fits this flash (each entry's header byte holds its point count here too, for
    95 % of entries or more). Such an object is used by the code even if the bench run never took
    the path, or the interpolator read only part of it. Empty set when no build fits."""
    import glob as _g
    best, bset = 0.0, set()
    for p in _g.glob(os.path.join(DISASM, 'builds', '*', 'code_maps.csv')) + [os.path.join(DISASM, 'out', 'code_maps.csv')]:
        try: rows_ = list(csv.DictReader(open(p, encoding='utf-8', errors='ignore')))
        except OSError: continue
        good = tot = 0; S = set()
        for r in rows_:
            try:
                h = int(r['header'], 16); nx = int(r['nx'])
            except (ValueError, KeyError): continue
            tot += 1
            good += 0 <= h < len(flash) and flash[h] == nx
            for k in ('address', 'x', 'y'):
                if r.get(k, '').startswith('0x'): S.add(int(r[k], 16))
        if tot >= 200 and good / tot > best: best, bset = good / tot, S
    return bset if best >= 0.95 else set()


_PIDALL = {}
def pid_all(sw):
    """name (upper) -> every address the software's PID / RAM table gives it (some names are in
    the table twice: TMOTLIN is both a status bit 0x3018xx.1 and the byte 0x3049xx on 50WRHJ)."""
    if sw in _PIDALL: return _PIDALL[sw]
    out = {}
    try: p = addrs.addrport.catalog.X(sw) + '_PID_RAM.csv'
    except Exception: p = None
    if p and os.path.exists(p):
        ac = 3
        for r in csv.reader(open(p, encoding='utf8', errors='ignore')):
            if r and r[0] == 'PID' and 'Address' in r: ac = r.index('Address'); continue
            if len(r) > ac and r[ac].startswith('0x'):
                out.setdefault(r[1].upper(), set()).add(int(r[ac], 16))
    _PIDALL[sw] = out
    return out


def pid_agrees(sw, name, a):
    """Does the software's own identifier table (PID / RAM csv) put this name at this address?
    'yes', 'no (table: 0x...)' or '' when the table has no such name."""
    p = pid_all(sw)
    v = p.get(name.upper()) or p.get(re.sub(r'_\d+$', '', name.upper()))
    if not v: return ''
    return 'yes' if (a in v or (a & ~1) in v) else 'no (table: %s)' % ', '.join('0x%X' % t for t in sorted(v))


def value(e, a, word, signed, factor, offset):
    if word:
        v = e.cpu.phys_read16(a & ~1)
        if signed and v & 0x8000: v -= 0x10000
    else:
        v = e.cpu.phys_read8(a)
        if signed and v & 0x80: v -= 0x100
    return v * factor + offset


# plausibility: (name pattern, phase, lo, hi) on the scaled value
PLAUS = [
    (r'^nmot(_w)?$', 'idle', 600, 1200), (r'^nmot(_w)?$', 'wot', 3000, 7000),
    (r'^rl(_w)?$', 'idle', 5, 40), (r'^rl(_w)?$', 'wot', 50, 250),
    (r'^wped(_w)?$', 'idle', -1, 10), (r'^wped(_w)?$', 'wot', 40, 101),
    (r'^ub$', 'idle', 10, 16), (r'^(tmot|tmotlin|tmot_w)$', 'idle', 40, 120),
    (r'^(pvdks?_w|pvd_w)$', 'idle', 150, 1200), (r'^(pvdks?_w|pvd_w)$', 'wot', 900, 3200),
    (r'^(pu|pu_w)$', 'idle', 850, 1150), (r'^(ps_w|psdss_w)$', 'idle', 150, 1100),
    (r'^vfzg$', 'idle', -1, 5),
]


def xdf_for(flash):
    sys.path.insert(0, PICKER)
    import xdf_picker
    sw, wra, cands, how = xdf_picker.identify(flash)
    if not cands: return None, how
    p = os.path.join(PICKER, 'XDF_definitions', cands[0] + '.xdf')
    return (p if os.path.exists(p) else None), '%s (%s)' % (cands[0], how)


def run(sw, log=lambda *a: None):
    L = lib()
    flash = open(catalog.B(sw), 'rb').read()
    # pass 1: key-on only, to find the bulk readers (checksums, memory tests)
    with contextlib.redirect_stdout(io.StringIO()):
        c = Car(flash); e = c.e
    L.cpu_rmap_ignore(e.cpu.h, 0, 0); L.cpu_rmap(e.cpu.h, 2)
    c.run(30_000_000)
    L.cpu_rmap(e.cpu.h, 0)
    n = 0x100000
    cnt = bytes(ctypes.cast(L.cpu_rmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * n)).contents)
    pcs = list(ctypes.cast(L.cpu_rmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (3 * n))).contents)
    bulk = mapcensus.bulk_readers(cnt, pcs)
    # pass 2: the drive, write map and read map on
    with contextlib.redirect_stdout(io.StringIO()):
        c = Car(flash); e = c.e
    L.cpu_rmap_ignore(e.cpu.h, 0, 0)
    for pc in bulk: L.cpu_rmap_ignore(e.cpu.h, pc - 0x40, pc + 0x40)
    L.cpu_rmap(e.cpu.h, 2); L.cpu_wmap(e.cpu.h, 2)
    chans = channels(sw); snap = {}
    def take(ph): snap[ph] = [value(e, a, w, s, f, o) for _, _, a, w, s, f, o, _, _ in chans]
    rpm = lambda: R(e, c.A['NMOT_W']) * 0.25
    eng = Engine(c)
    with contextlib.redirect_stdout(io.StringIO()):
        c.start(900, hook=eng)
    wn = 0x30000
    init_w = bytes(ctypes.cast(L.cpu_wmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * wn)).contents)
    L.cpu_wmap(e.cpu.h, 2)                                   # from here: writes of the running engine
    c.set_pedal(0.2); c.run(4_000_000, hook=eng); c.set_pedal(0.08); c.run(8_000_000, hook=eng)
    take('idle'); idle_rpm = rpm()
    veh = Vehicle(c, eng); veh.start(1800)
    c.set_pedal(0.15); c.run(6_000_000, hook=veh)
    c.set_pedal(0.6); peak = 0
    while rpm() < 6200 and e.states < 2_500_000_000:
        c.run(400_000, hook=veh)
        if rpm() > 4500 and not peak: take('wot'); peak = 1
    if not peak: take('wot')
    c.set_pedal(0.08); c.run(8_000_000, hook=veh)
    L.cpu_rmap(e.cpu.h, 0); L.cpu_wmap(e.cpu.h, 0)
    run_w = bytes(ctypes.cast(L.cpu_wmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * wn)).contents)
    run_pc = list(ctypes.cast(L.cpu_wmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * wn)).contents)
    cnt = bytes(ctypes.cast(L.cpu_rmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * n)).contents)
    pcs = list(ctypes.cast(L.cpu_rmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (3 * n))).contents)

    rows = []
    # logging channels
    for k, (fn, name, a, word, signed, f, o, units, desc) in enumerate(chans):
        i = wmap_index(a)
        vi, vw = snap['idle'][k], snap['wot'][k]
        if i is None:
            st, why = 'suspect', 'address outside the RAM the emulator maps'
            if a < 0xE000 or 0x10000 <= a < 0x100000: st, why = 'suspect', 'address in flash, not RAM'
        else:
            idx = [i, i + 1] if word and not a & 1 else [i]
            rw = max(run_w[j] for j in idx if j < wn); iw = max(init_w[j] for j in idx if j < wn)
            if rw:
                st, why = 'confirmed', 'written by code at %05X (%s%d writes)' % (run_pc[idx[0]] if run_w[idx[0]] else run_pc[idx[-1]], '>=' if rw == 255 else '', rw)
                for pat, ph, lo, hi in ([] if '5120' in fn else PLAUS):   # 5120 files: pressures x2 on a 5120 cal
                    if re.match(pat, name.lower()):
                        v = vi if ph == 'idle' else vw
                        if not lo <= v <= hi:
                            st, why = 'suspect', '%s: %.4g %s at %s, expected %g..%g' % (why, v, units, ph, lo, hi)
            elif iw:
                st, why = 'suspect', 'written only while the ECU initialises (%d writes), then constant' % iw
            else:
                st, why = 'not-written', 'no code write in key-on, idle, cruise, WOT or overrun'
        rows.append(dict(sw=sw, kind='channel', file=fn, name=name, address='0x%X' % a, status=st, detail=why,
                         idle='%.4g' % vi, wot='%.4g' % vw, desc=desc, pid=pid_agrees(sw, name, a)))
    # XDF objects
    xdf, how = xdf_for(flash)
    xstats = None
    if xdf:
        objs = mapcensus.read_xdf(xdf)
        covered = bytearray(0x100000)
        for title, kind, a, b, r_, c_, eb, axes in objs:
            for s, t in [(a, b)] + [(s, t) for _, s, t in axes]:
                for j in range(max(0, s), min(0x100000, t)): covered[j] = 1
        runs = mapcensus.clusters(cnt, covered)
        LA = lookup_args(flash)
        full = part = never = 0
        for title, kind, a, b, r_, c_, eb, axes in objs:
            if not mapcensus.in_cal(a): continue
            nread = sum(1 for j in range(a, b) if cnt[j]); size = b - a
            if nread == size: full += 1; continue
            if nread and a in LA: full += 1; continue     # a lookup's argument: read as the interpolator needs it
            if nread:
                part += 1
                if kind == 'table':
                    rows.append(dict(sw=sw, kind='map', file=os.path.basename(xdf), name=title, address='0x%05X' % a,
                                     status='partly read', detail='%d of %d bytes (%dx%d)' % (nread, size, r_, c_),
                                     idle='', wot='', desc='', pid=''))
                continue
            never += 1
            det = '%s %dx%d, %d bytes' % (kind, r_, c_, size)
            st = 'never read'
            if a in LA:
                st = 'never read, passed to a lookup by the code'
                det += '; the code passes this address to a map / curve lookup (a path the run did not take)'
                rows.append(dict(sw=sw, kind='map', file=os.path.basename(xdf), name=title, address='0x%05X' % a,
                                 status=st, detail=det, idle='', wot='', desc='', pid=''))
                continue
            # shifted: a table of 4+ bytes whose whole size, moved by d (|d| <= 0x20), is read by the
            # code and covered by no other object, with an unread or covered byte on both sides
            if kind == 'table' and size >= 4:
                ok = lambda j: cnt[j] and not covered[j]
                for d in sorted(range(-0x20, 0x21), key=abs):
                    if d and all(ok(j + d) for j in range(a, b)) and not ok(a + d - 1) and not ok(b + d):
                        st = 'never read, likely shifted'
                        det += '; the same size is read at 0x%05X (%+d), not covered by any object' % (a + d, d)
                        break
            rows.append(dict(sw=sw, kind='map', file=os.path.basename(xdf), name=title, address='0x%05X' % a,
                             status=st, detail=det, idle='', wot='', desc='', pid=''))
        used = sum(1 for lo, hi in mapcensus.CAL for j in range(lo, hi) if cnt[j])
        unc = sum(r[1] - r[0] for r in runs)
        xstats = dict(xdf=os.path.basename(xdf), how=how, objects=len(objs), full=full, part=part, never=never,
                      used=used, uncovered=unc, runs=len(runs),
                      big=[(r[0], r[1] - r[0]) for r in sorted(runs, key=lambda r: -(r[1] - r[0]))[:8]])
    summary = dict(sw=sw, idle_rpm=idle_rpm, peak_rpm=rpm(), bulk=bulk, xdf=xstats, how=how,
                   srst=e.srst_log()[1] if hasattr(e, 'srst_log') else None)
    return summary, rows


def _job(sw):
    t0 = time.time()
    try:
        s, r = run(sw)
    except Exception as ex:
        import traceback
        return dict(sw=sw, error=traceback.format_exc()), []
    s['secs'] = time.time() - t0
    return s, r


def write(base, sums, rows):
    with open(base + '.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['sw', 'kind', 'file', 'name', 'address', 'status', 'detail', 'idle', 'wot', 'desc', 'pid'])
        w.writeheader(); w.writerows(rows)
    L = []
    L.append('| software | channels | confirmed | suspect | not written | XDF | objects read fully / partly / never (likely shifted) | cal bytes read not in the XDF |')
    L.append('|---|---|---|---|---|---|---|---|')
    for s in sums:
        if 'error' in s:
            L.append('| %s | run failed | | | | | | |' % s['sw']); continue
        ch = [r for r in rows if r['sw'] == s['sw'] and r['kind'] == 'channel']
        k = lambda st: sum(1 for r in ch if r['status'] == st)
        x = s['xdf']
        if x:
            sh = sum(1 for r in rows if r['sw'] == s['sw'] and r['status'] == 'never read, likely shifted')
            xs = '%d / %d / %d (%d)' % (x['full'], x['part'], x['never'], sh); unc = '%d in %d runs' % (x['uncovered'], x['runs'])
        else:
            xs = unc = '-'
        L.append('| %s | %d | %d | %d | %d | %s | %s | %s |' % (s['sw'], len(ch), k('confirmed'), k('suspect'), k('not-written'),
                                                          x['xdf'] if x else (s.get('how') or 'none'), xs, unc))
    return L


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('sw', nargs='+'); ap.add_argument('--jobs', type=int, default=1)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'out', 'series_check'))
    a = ap.parse_args()
    if a.jobs > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=a.jobs) as ex:
            res = list(ex.map(_job, a.sw))
    else:
        res = [_job(sw) for sw in a.sw]
    sums = [s for s, _ in res]; rows = [r for _, rr in res for r in rr]
    for s in sums:
        if 'error' in s: print(s['sw'], 'ERROR', s['error'][-600:])
        else: print('%-11s idle %4.0f rpm  peak %4.0f rpm  bulk readers %s  %s  [%ds]' % (
            s['sw'], s['idle_rpm'], s['peak_rpm'], ' '.join('%05X' % p for p in s['bulk']) or '-', s['how'], s['secs']))
    table = write(a.out, sums, rows)
    open(a.out + '_table.md', 'w', encoding='utf-8').write('\n'.join(table) + '\n')
    print('\n'.join(table))
