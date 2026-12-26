"""Read check (list item 8): is a flash read / file sound before it is used or flashed?

    python readcheck.py BIN [BIN ...] [--no-boot] [--out report.txt]

Checks, each with OK / WARN / FAIL:
  1. size              512 KB or 1 MB
  2. blank / stuck     long runs of FF or 00 where the stock file of the same software has data
                       (truncated or partly failed reads)
  3. identity          build stamp (e.g. 70195G8 ME7010905051511) and dataset tag (23GPPVDC),
                       and the software they belong to (stock bins in catalog.py)
  4. checksums         every checksum descriptor in the file: 16 bytes start, end, sum, ~sum,
                       found by scanning (the Level-2 monitoring table near 0x17C7C and the
                       per-16 KB multipoint table at 0x1F800 on the 40/50/60 series). Each sum is
                       recomputed over its words. A wrong one: the ECU resets or refuses the file.
  5. code vs stock     bytes that differ from the stock file of the same software above 0x28000
                       (code area): patched code (launch control, SD, map switching ...) or a
                       damaged read
  6. per-car areas     0xE000-0xFFFF (internal-RAM window: what the reader saw there, not flash)
                       and 0x6005-0x6007 differ from car to car; reported, not judged
  7. boot              boots in the emulator: resets in 20 M instructions of key-on, then the rpm
                       it computes from a 2000 rpm crank signal
"""
import sys, os, re, struct, argparse
os.environ.setdefault('ME7_SPI', '3')
import catalog, fastemu, behave
import c167dis as D

from paths import FOUNDATION
sys.path.insert(0, FOUNDATION + '/ECU_File_Archiver')
import ECU_File_Archiver as ARC          # same identification as the archive (ID block, code fingerprints)


def checksum_table(f):
    out = []; n = len(f)
    for o in range(0, n - 16, 2):
        a, b, s, c = struct.unpack_from('<IIII', f, o)
        if s ^ c == 0xFFFFFFFF and s and a < b < 0x100000 and b - a < 0x80000 and (b - a) % 2 == 1 and a % 2 == 0:
            if b >= n: out.append((o, a, b, None, s, None)); continue       # past the end of the file
            tot = sum(struct.unpack_from('<%dH' % ((b - a + 1) // 2), f, a)) & 0xFFFFFFFF
            out.append((o, a, b, tot == s, s, tot))
    return out


def identity(f):
    r = ARC.identify_flash(f)
    return r or {}


_SIDX = None
def stock_index():
    """(software, code release) -> stock bin: the catalog bins first, then everything in Flash Bins/Stock"""
    global _SIDX
    if _SIDX is None:
        import glob
        from paths import STOCK
        _SIDX = {}; ps = []
        for k in catalog.BINS:
            try: ps.append(catalog.B(k))
            except Exception: pass
        ps += sorted(glob.glob(STOCK + '/**/*.bin', recursive=True))
        for q in ps:
            try:
                if os.path.getsize(q) not in (0x80000, 0x100000): continue
                r = ARC.identify_flash(open(q, 'rb').read())
            except Exception: continue
            if r and r.get('software') and not r.get('partial'):
                _SIDX.setdefault((r['software'].rstrip('?'), r.get('definition', '')), q)
    return _SIDX


def stock_for(sw, definition=''):
    """a stock read of the same software and the same code release (definition fingerprint)"""
    if not sw: return None
    q = stock_index().get((sw, definition))
    return (sw, q) if q else None


def runs(f, val, minlen):
    out = []; i = 0; n = len(f); pat = bytes([val]) * minlen
    while True:
        j = f.find(pat, i)
        if j < 0: break
        k = j + minlen
        while k < n and f[k] == val: k += 1
        out.append((j, k)); i = k
    return out


def nmot_lib(sw):
    """NMOT_W address from the software's logging-library PID table"""
    for k in [k for k in catalog.BINS if k == sw or (sw == '50WRHJ' and k.startswith('50WRHJ'))]:
        try:
            for l in open(catalog.X(k) + '_PID_RAM.csv', errors='replace'):
                c = l.split(',')
                if len(c) > 3 and c[1].strip().upper() == 'NMOT_W' and c[3].startswith('0x'): return int(c[3], 16)
        except OSError: pass
    return None


def nmot_addr(f, sw=''):
    a = nmot_lib(sw)
    if a: return a
    m = re.search(re.escape(bytes.fromhex('e6f5000ee6f22707')), f)
    if not m: return None
    rd = lambda a: f[a]; a = m.start(); seen = False
    for _ in range(14):
        t, s = D.dis(rd, a); a += s
        if t.startswith('DIVLU'): seen = True
        if seen and t.startswith('MOV [') and t.endswith('R2'): return int(t[5:9], 16)
    return None


def _start(f):
    if len(f) < 0x100000: f = f + b'\xff' * (0x100000 - len(f))
    e = fastemu.make(f); e.set_ignore_srst(True); e.pin_in(*behave.kl15_pin(f))
    for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
    return e, f


def boot(f, sw=''):
    e, f = _start(f)
    e.run(20_000_000)
    r0 = len(e.srst_reasons()); sites0 = sorted({a for a, _, _ in e.srst_reasons()})
    na = nmot_addr(f, sw); rpm = None
    if na:
        e.crank(2000, cc=(15,), bits=(15,)); e.run(6_000_000)
        rpm = e.cpu.phys_read16(na) * 0.25
    return r0, sites0, len(e.srst_reasons()), rpm


_USE = {}
def usage(path):
    """What the software does with each flash byte in key-on + 2000 rpm crank:
    'x' executed, 'd' read as data (bulk readers such as checksums left out), '.' neither."""
    if path in _USE: return _USE[path]
    import ctypes
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'car'))
    import mapcensus
    L = mapcensus._lib(); f0 = open(path, 'rb').read(); n = 0x100000; ign = []
    for _ in range(2):
        e, f = _start(f0)
        L.cpu_rmap_ignore(e.cpu.h, 0, 0)
        for pc in ign: L.cpu_rmap_ignore(e.cpu.h, pc - 0x40, pc + 0x40)
        L.cpu_rmap(e.cpu.h, 2); e.profile(True)
        e.run(20_000_000)
        e.crank(2000, cc=(15,), bits=(15,)); e.run(10_000_000)
        L.cpu_rmap(e.cpu.h, 0)
        cnt = bytes(ctypes.cast(L.cpu_rmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * n)).contents)
        if ign: break
        pcs = list(ctypes.cast(L.cpu_rmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (3 * n))).contents)
        mapcensus.CAL[:] = [(0x10000, n)]
        ign = mapcensus.bulk_readers(cnt, pcs) or [0]
    prof = ctypes.cast(e.cpu.L.cpu_prof(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (n // 2))).contents
    u = bytearray(b'.' * n)
    for k in range(n):
        if cnt[k]: u[k] = ord('d')
    for w in range(n // 2):
        if prof[w]: u[2 * w] = u[2 * w + 1] = ord('x')
    _USE[path] = bytes(u)
    return _USE[path]


def xdf_objects(sw, definition=''):
    """(start, end, title) of the software's XDF in the XDF picker's definition folder, if there is one"""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'car'))
    import mapcensus
    for k in [d for d in (definition or '').split(' / ') if d] + [sw]:
        q = FOUNDATION + '/Sanders_Auto_XDF_Picker/XDF_definitions/%s.xdf' % k
        if os.path.exists(q):
            try: return [(o[2], o[3], o[0].split(' - ')[0].strip()) for o in mapcensus.read_xdf(q)]
            except Exception: return []
    return []


def label(runs, objs):
    out = []
    for a0, b0 in runs:
        t = []
        for lo, hi, title in objs:
            if lo <= b0 and hi > a0 and title not in t: t.append(title)
        out.append('0x%05X-0x%05X%s' % (a0, b0, ' (%s)' % ', '.join(t[:3]) if t else ''))
    return out


def diff_runs(f, rf, lo, hi, gap=16):
    d = [k for k in range(lo, min(hi, len(f), len(rf))) if f[k] != rf[k]]
    if not d: return []
    rr = []; s0 = p0 = d[0]
    for k in d[1:]:
        if k - p0 > gap: rr.append((s0, p0)); s0 = k
        p0 = k
    rr.append((s0, p0)); return rr


def check(path, do_boot=True):
    f = open(path, 'rb').read(); n = len(f); R = []
    W = lambda lvl, what, msg: R.append((lvl, what, msg))
    W('OK' if n in (0x80000, 0x100000) else 'FAIL', 'size', '%d bytes' % n)
    r = identity(f); sw = r.get('software', '').rstrip('?')
    st = stock_for(sw, r.get('definition', '')); ref = st[1] if st else None
    if r:
        W('WARN' if r.get('partial') else 'OK', 'identity', '%s, dataset %s, %s%s' % (
            sw or '?', r.get('dataset') or '?', r.get('image', ''),
            ''.join('; ' + x for x in r.get('notes', []))))
    else:
        W('WARN', 'identity', 'not recognised as a Volvo ME7 flash (no ID block, no code fingerprint)')
    if ref and os.path.samefile(ref, path): ref = None   # it is the stock file itself
    rf = open(ref, 'rb').read() if ref else None
    cs = checksum_table(f)
    wrong = [c for c in cs if c[3] is False]; past = [c for c in cs if c[3] is None]
    # blank / stuck runs: bad where the stock file has data there, or (no stock file) where the
    # checksum over them fails or no checksum covers them. FF space that a correct checksum
    # covers is genuinely unprogrammed (upper flash of the 20/40/10 series).
    bad = []; free = []
    for val in (0xFF, 0x00):
        for a, b in runs(f, val, 0x800):
            if 0xE000 <= a < 0x10000: continue
            if rf and len(rf) == n:
                data = sum(1 for k in range(a, b, 16) if rf[k] != val)
                if data > (b - a) // 16 // 4: bad.append((a, b, val))
            elif b - a >= 0x4000:
                cov = [c for c in cs if c[1] < b and c[2] >= a and c[3] is not None]
                top = max([c[2] for c in cs if c[3] is not None] or [0])
                if val == 0xFF and not cov and a > top and b >= n - 0x100: free.append((a, b))
                elif not cov or any(not c[3] for c in cov): bad.append((a, b, val))
    if bad:
        pad = any(a <= 0x90000 and b >= n - 0x100 for a, b, _ in bad)
        W('FAIL', 'blank', 'long %s runs where there should be data: %s%s' % (
            '/'.join(sorted({'%02X' % v for _, _, v in bad})), ' '.join('0x%05X-0x%05X' % (a, b) for a, b, _ in bad[:6]),
            ' - the upper part is padding: a partial read (512 KB read saved as 1 MB?)' if pad else ''))
    else:
        W('OK', 'blank', 'no blank or stuck stretches' + (' (compared with stock)' if rf and len(rf) == n else '') +
          ''.join('; 0x%05X-0x%05X is unprogrammed (FF beyond the last checksummed block, normal)' % r for r in free))
    if not cs: W('WARN', 'checksums', 'no checksum descriptors found (unknown layout)')
    elif wrong or past:
        mon = [c for c in wrong if not 0x1F800 <= c[0] < 0x20000]; blk = [c for c in wrong if 0x1F800 <= c[0] < 0x20000]
        lst = lambda L: ' '.join('0x%05X-0x%05X' % (a, b) for o, a, b, _, _, _ in L[:8]) + (' ...' if len(L) > 8 else '')
        if mon: W('FAIL', 'checksums', 'monitoring checksum wrong (the running software checks it; 50GPHJ resets at 0x3685E): %s (table 0x%05X)' % (
            lst(mon), mon[0][0]))
        if blk: W('WARN', 'checksums', '%d of %d block checksums (table 0x1F800) wrong: %s - checked by the flash tool / boot, '
                  'not by the running software; correct the checksums before flashing' % (len(blk), len([c for c in cs if 0x1F800 <= c[0] < 0x20000]), lst(blk)))
        if past: W('FAIL', 'checksums', '%d checksums cover addresses past the end of the file (up to 0x%05X): the read is short' % (
            len(past), max(c[2] for c in past)))
    else: W('OK', 'checksums', 'all %d correct' % len(cs))
    # changes vs stock, by what the stock software does with those bytes
    if rf and len(rf) == n:
        rr = [r for r in diff_runs(f, rf, 0x10000, n) if not (0x17F68 <= r[0] and r[1] < 0x18000)]
        u = usage(ref)
        big = sum(1 for a0, b0 in rr for k in range(a0, b0 + 1) if u[k] == 120)     # changed bytes the stock runs
    if rf and len(rf) == n and big > 0x2000:
        W('INFO', 'code', 'not compared: %d KB of running code differ from the stock read %s - a different code build of %s' % (
            big // 1024, os.path.basename(ref), sw))
    elif rf and len(rf) == n:
        kinds = {'x': [], 'd': [], '.': [], 'e': []}
        for a0, b0 in rr:
            seg = u[max(0, a0 - 2):b0 + 3]
            k = 'x' if b'x' in seg else 'd' if b'd' in seg else 'e' if b0 - a0 >= 15 and rf[a0:b0 + 1].count(rf[a0]) == b0 - a0 + 1 and rf[a0] in (0xFF, 0x44, 0x00) else '.'
            kinds[k].append((a0, b0))
        nb = lambda L: sum(b0 - a0 + 1 for a0, b0 in L)
        fmt = lambda L: ' '.join('0x%05X-0x%05X' % r for r in L[:8]) + (' ...' if len(L) > 8 else '')
        if kinds['x']:
            objs = xdf_objects(sw, r.get('definition', ''))
            W('WARN', 'code', '%d places in code the stock software runs (%d bytes): %s' % (
                len(kinds['x']), nb(kinds['x']), ' '.join(label(kinds['x'][:12], objs)) + (' ...' if len(kinds['x']) > 12 else '')))
        else: W('OK', 'code', 'no change in code the stock software runs')
        if kinds['e']:
            W('INFO', 'added', '%d stretches written into flash that is empty in stock (filler FF / 44 / 00) - new code or relocated maps (%d bytes): %s' % (
                len(kinds['e']), nb(kinds['e']), ' '.join(label(kinds['e'][:8], xdf_objects(sw, r.get('definition', '')))) + (' ...' if len(kinds['e']) > 8 else '')))
        if kinds['d'] or kinds['.']: W('INFO', 'data', '%d places in data the software reads (maps etc., %d bytes); %d places not used in key-on/crank (%d bytes)%s' % (
            len(kinds['d']), nb(kinds['d']), len(kinds['.']), nb(kinds['.']), (': ' + fmt(kinds['.'])) if kinds['.'] else ''))
    else:
        W('INFO', 'code', 'no stock file of this software to compare with' if not st else
          'this is the stock file' if not rf else 'not compared: the stock file is %d bytes, this one %d' % (len(rf), n))
    ram = sum(1 for k in range(0xE000, 0x10000) if f[k] != 0xFF) if n > 0x10000 else 0
    W('INFO', 'per-car', '0xE000-0xFFFF: %s; 0x6005-0x6007 = %s' % (
        'RAM image from the reader (%d bytes not FF), ignored by the ECU' % ram if ram else 'blank', f[0x6005:0x6008].hex()))
    if do_boot:
        r0, sites, r1, rpm = boot(f, sw)
        if r0: W('FAIL', 'boot', '%d resets in key-on (at %s)' % (r0, ' '.join('0x%05X' % s for s in sites)))
        elif rpm is None: W('WARN', 'boot', 'boots; rpm variable not found, crank test skipped')
        elif abs(rpm - 2000) > 50: W('WARN', 'boot', 'boots; rpm reads %.0f for a 2000 rpm crank signal' % rpm)
        else: W('OK', 'boot', 'boots with no reset; computes %.0f rpm from a 2000 rpm crank signal%s' % (
            rpm, '' if r1 == r0 else ' (%d resets after crank)' % (r1 - r0)))
    return R


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bins', nargs='+'); ap.add_argument('--no-boot', action='store_true'); ap.add_argument('--out')
    a = ap.parse_args(); out = []
    for p in a.bins:
        res = check(p, not a.no_boot)
        worst = 'FAIL' if any(r[0] == 'FAIL' for r in res) else 'WARN' if any(r[0] == 'WARN' for r in res) else 'OK'
        lines = ['%s: %s' % (os.path.basename(p), worst)] + ['  %-4s %-9s %s' % r for r in res]
        print('\n'.join(lines) + '\n', flush=True); out += lines + ['']
    if a.out: open(a.out, 'w').write('\n'.join(out) + '\n')
