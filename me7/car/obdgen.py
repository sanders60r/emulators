"""Build-generic OBD readiness (mode 01 PID 01) and fault-path map for ME7 P2 softwares, derived
from the flash by code pattern (17 Dec 2026).

Why: the 2003-2004 builds (50Q*, 40L*) have no OBD-on-CAN at all: their CAN setup has no receive
object for 0x18DB33F1 / 0x18DA10F1 and no transmit object for 0x18DAF110 (J1979 goes over the
K-line there, which the bench does not model), so drivecycle.obd_mode01() gets no answer. Their
PID tables also name only ~108 of the 184 fault-path words (no SFPFP1P / SFPFP2P ...), so
faults.stored() misses faults the ECU does store (pedal 0.0: AE 11 answers 9520 9530, harness
showed nothing).

What is derived (all checked on 50QFHJ 50QGHJ 50QHHJ 50QKHJ 40LLHJ 40LPHJ 40LRHJ 40LNHJ 40LISC
40LKMA; the fault-path parts also on 50GPHJ):
  * SFP block base: MOV R4,#base; [MOV(BZ) R5,Rx;] SHL R5,#1; ADD R4,R5 (DFPM code indexing
    the status words by fault-path number). Most frequent immediate wins.
  * Volvo DTC table: SHL Rx,#1; EXTP #pg,#2; MOV Ry,[Rx+#off] (the D2 AE 11 code lookup). One
    code per path on the 2003-04 builds, four (per error class) on 2005+ (50GPHJ).
  * J1979 mode 01 PID 01 builder of the K-line handler (2003-04 builds):
      A = count fn(1) | 0x80 if MILSTAT & 0x40; B = 4 | 1 if CW & 0x200 | 2 if CW & 0x100;
      C = EVSUP1; D = READY
    count fn = fault-memory entries (n at [cnt], base + i*0x54, status word +4) with status
    bits 2 and 1 set.
"""
import os, re, sys
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_w = lambda b: int.from_bytes(b, 'little')
_dpp2 = lambda x: 0x300000 + (x & 0x3FFF)          # DPP2 = page 0xC0 on all these builds
_pg = lambda p, x: (p << 14) | (x & 0x3FFF)

SFP_BASE = re.compile(rb'\xE6\xF4(..)(?:[\xF0\xC0].)?\x5C\x15\x00\x45', re.S)
DTC_TAB = re.compile(rb'\x5C[\x10-\x1F]\xD7\x50(.)\x00\xD4.(..)', re.S)
PID01 = re.compile(rb'\xE0\x1C\xDA(.)(..)\xB9.\xD7\x40(.)\x00\xC2\xF4(..)\x66\xF4\x40\x00.{2,24}?'
                   rb'\xF2\xF4(..)\x66\xF4\x00\x02.{2,24}?\xF2\xF4(..)\x66\xF4\x00\x01.{2,24}?'
                   rb'\xD7\x40(.)\x00\xF3[\xF0-\xFF](..)\xE4.\x04\x00\xD7\x40(.)\x00\xF3[\xF0-\xFF](..)\xE4.\x05\x00', re.S)
FMEM = re.compile(rb'\x43\xF8(..)\x8D\x02\xE0\x04\xDB\x00\xE6\xF4(..)\xE6\xF5(.)\x00\xF0\x3C\xC0\x62\xE6\xF3(..)\x1B\x23', re.S)

_D = {}


def derive(f):
    """Addresses for one flash image (bytes). Keys missing when a pattern does not match."""
    import hashlib
    key = hashlib.md5(f).hexdigest()
    if key in _D: return _D[key]
    d = {}
    c = Counter(_w(m.group(1)) for m in SFP_BASE.finditer(f) if 0xB800 <= _w(m.group(1)) < 0xBE00)
    if c: d['sfp_base'] = _dpp2(c.most_common(1)[0][0])
    c = Counter(_pg(m.group(1)[0], _w(m.group(2))) for m in DTC_TAB.finditer(f))
    if c:
        t = c.most_common(1)[0][0]; d['dtc_tab'] = t
        rd = lambda o: _w(f[o:o + 2])
        # one code per path, or four (2005+: many 0xFFFF fillers in each group of four)
        run = 0
        while rd(t + 2 * run) >= 0x1000 and run < 2000: run += 1
        ff = sum(rd(t + 2 * i) == 0xFFFF for i in range(run))
        d['dtc_per_path'] = 4 if ff > run // 10 else 1
        d['n_paths'] = run // d['dtc_per_path']   # Q/L: ends after a 0xDFFF filler entry
    m = PID01.search(f)
    if m:
        g = m.groups()
        d.update(pid01_count_fn=(g[0][0] << 16) | _w(g[1]), milstat=_pg(g[2][0], _w(g[3])),
                 cdword=_dpp2(_w(g[4])), evsup1=_pg(g[6][0], _w(g[7])), ready=_pg(g[8][0], _w(g[9])))
    m = FMEM.search(f)
    if m:
        g = m.groups()
        d.update(fmem_n=_dpp2(_w(g[0])), fmem_base=_pg(g[2][0], _w(g[1])), fmem_stride=_w(g[3]))
    _D[key] = d
    return d


def dtc_codes(f, d, idx):
    """Volvo D2 codes (as AE 11 answers them) of fault path idx."""
    t, k = d['dtc_tab'], d['dtc_per_path']
    cs = [_w(f[t + 2 * (k * idx + j): t + 2 * (k * idx + j) + 2]) for j in range(k)]
    return [x for x in cs if x not in (0xFFFF, 0xDFFF)]


def sfp_map(f, csv_names=None):
    """{addr: (name, description)} for every fault-path status word of the build: the PID-table
    name where the table has one inside the block, else 'SFP#idx' with its Volvo code(s)."""
    d = derive(f)
    if 'sfp_base' not in d or 'n_paths' not in d: return dict(csv_names or {})
    b, n = d['sfp_base'], d['n_paths']
    out = {}
    for i in range(n):
        a = b + 2 * i; codes = dtc_codes(f, d, i)
        if i == 0 and not (csv_names and a in csv_names): continue   # dummy top-of-table path
        label = 'ECM-' + '/'.join('%04X' % x for x in codes) if codes else 'no code'
        if csv_names and a in csv_names: out[a] = (csv_names[a][0], csv_names[a][1] + ' [' + label + ']')
        else: out[a] = ('SFP#%d' % i, 'fault path %d (no PID-table name) [%s]' % (i, label))
    return out


def fault_memory(car, f):
    """Entries of the ECU's fault memory: [(path idx, class word, status word)]."""
    from carsim import R, B
    d = derive(f)
    if 'fmem_base' not in d: return None
    n = B(car.e, d['fmem_n']); out = []
    for i in range(min(n, 64)):
        a = d['fmem_base'] + i * d['fmem_stride']
        out.append((B(car.e, a), R(car.e, a + 2), R(car.e, a + 4)))
    return out


def pid01(car, f):
    """Mode 01 PID 01 as the build's own J1979 handler computes it (from RAM), in the same form
    as drivecycle.obd_mode01: bytes [len, 0x41, 0x01, A, B, C, D]; None if not derivable."""
    from carsim import R, B
    d = derive(f)
    if not all(k in d for k in ('milstat', 'cdword', 'evsup1', 'ready', 'fmem_base')): return None
    cnt = sum(1 for _, _, st in fault_memory(car, f) if st & 0x4 and st & 0x2)
    A = min(cnt, 0x7F) | (0x80 if B(car.e, d['milstat']) & 0x40 else 0)
    cw = R(car.e, d['cdword'] & ~1)
    Bb = 4 | (1 if cw & 0x200 else 0) | (2 if cw & 0x100 else 0)
    return bytes([6, 0x41, 0x01, A, Bb, B(car.e, d['evsup1']), B(car.e, d['ready'])])


# --- D2 cross-check: the ECU's own diagnostic answers over CAN (0x000FFFFE, Antler's framing) ---
def d2(car, payload, wait_s=0.5, ecu=0x7A, sec=13_333_333):
    data = [ecu] + list(payload)
    bus = car.bus; was = bus.log_tx; bus.log_tx = True; n0 = len(bus.tx)
    bus.send(0x000FFFFE, bytes([0xC8 + len(data)] + data + [0] * (7 - len(data))))
    got = []; ids = set()
    for _ in range(int(wait_s * 100)):
        car.run(sec // 100)
        for t, i, dd in bus.tx[n0:]:
            if not got:
                if dd[0] & 0x80 and len(dd) > 2 and dd[1] == ecu and dd[2] in (0x7F, payload[0] + 0x40):
                    got.append(dd); ids.add(i)
            elif i in ids: got.append(dd)
        n0 = len(bus.tx)
        if got and got[-1][0] & 0x40: break
    bus.log_tx = was
    if not got: return None
    res = []
    for k, dd in enumerate(got):
        h = dd[0]
        n = (h & 0x07) if (k == 0 and h & 0x40) else (h - 0x48 if (k and h & 0x40) else 7)
        res += list(dd[1:1 + n])
    return bytes(res)


def d2_dtcs(car):
    """Codes from D2 AE 11 (read DTCs), as Antler reads them."""
    r = d2(car, [0xAE, 0x11])
    if not r or r[1] != 0xEE: return None
    body = r[3:]
    return ['%04X' % _w(body[i:i + 2][::-1]) for i in range(0, len(body) - 1, 2) if body[i:i + 2] not in (b'\0\0', b'\xff\xff')]
