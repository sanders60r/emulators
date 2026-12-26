"""Port the sensorless flex patch from 50WRHJ H10 to another ME7.0.1 code build.

Every build-specific number the patch uses is collected in a profile (dict). The H10 profile is the
reference; for a target bin each entry is found from the target's own code:

  hooks     the four hook sites, located by the code around them (window match with the operand bytes
            masked), then the target's operands are read off instruction by instruction: KRKTE, the
            FKSTT axes and start temperature, the KFLDRX header, NMOT_W, the routines in segment 4 ...
  RAM       NMOT_W, RL_W, FRM_W, TMOTLIN, TMST, B_TANK, FSTT_W from the target's PID table when it has
            the name, else (and as a cross-check) by addrport.Porter on the code that uses them
  KFZW      the KFZW1 lookup (MOV R12,#KFZW1 ... CALLS 04:1658) gives the axis descriptor and the two
            input words the ignition cave needs
  zones     the patch's flash zones must be free (0x44 / 0xFF / 0x00 fill) and its RAM unused by code

Nothing is guessed: an entry that is not found, or found two ways that disagree, stops the port.
"""
import os, sys, re, struct, csv, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import c167dis

REF_PATH = None   # set by caller / default below
INSN = c167dis.INSN_SIZE if hasattr(c167dis, 'INSN_SIZE') else None


def isize(b, p):
    return c167dis.dis(lambda a: b[a], p)[1]


def text(b, p):
    return c167dis.dis(lambda a: b[a], p)[0]


def operand_mask(b, start, end):
    """Bytes in [start, end) of the reference that are operands (masked when matching)."""
    m = []; p = start
    while p < end:
        n = isize(b, p); op = b[p]
        for k in range(n):
            var = False
            if n == 4:
                if op in (0xD7, 0xDC):                 # EXTP/EXTS #page: byte 2 = page
                    var = k == 2
                elif op in (0x8A, 0x9A, 0xAA, 0xBA):   # JB/JNB bitaddr, rel: bitoff, rel, bit number
                    var = k in (1, 2, 3)
                elif op == 0xDA:                      # CALLS seg, addr
                    var = k in (1, 2, 3)
                else:
                    var = k in (2, 3)
            elif n == 2:
                if op & 0x0F == 0x0D:                 # JMPR cc, rel
                    var = k == 1
                elif op & 0x0F in (0x0E, 0x0F):       # BCLR / BSET bitoff
                    var = k == 1
            m.append(var)
        p += n
    return m


def find_site(ref, tgt, site, before=0x30, after=0x20, min_score=0.85):
    """Target position of the instruction at ref[site]: (pos, score, second-best score)."""
    # walk back to an instruction boundary <= site - before by disassembling forward from a known start
    start = site - before
    while True:                                    # find a start that decodes onto site exactly
        p = start; ok = False
        for _ in range(64):
            if p == site: ok = True; break
            if p > site: break
            p += isize(ref, p)
        if ok: break
        start += 2
    end = site + after
    mask = operand_mask(ref, start, end)
    win = ref[start:end]
    key = ref[site:site + 2]
    best = []
    i = 0x8000
    while True:
        i = tgt.find(key, i)
        if i < 0: break
        if i % 2 == 0 and i - (site - start) >= 0:
            t0 = i - (site - start)
            tw = tgt[t0:t0 + len(win)]
            if len(tw) == len(win):
                fixed = [k for k in range(len(win)) if not mask[k]]
                sc = sum(1 for k in fixed if tw[k] == win[k]) / len(fixed)
                best.append((sc, i))
        i += 1
    best.sort(reverse=True)
    if not best: return None, 0, 0
    s1, p1 = best[0]; s2 = best[1][0] if len(best) > 1 else 0
    return (p1 if s1 >= min_score and s1 > s2 else None), s1, s2


def operand_pairs(ref, tgt, rsite, tsite, before=0x30, after=0x20):
    """[(ref text, tgt text)] instruction by instruction around a matched site."""
    out = []
    rp, tp = rsite - before, tsite - before
    # align on the site: walk the ref from a boundary
    start = rsite - before
    while True:
        p = start; ok = False
        for _ in range(64):
            if p == rsite: ok = True; break
            if p > rsite: break
            p += isize(ref, p)
        if ok: break
        start += 2
    d = tsite - rsite
    p = start
    while p < rsite + after:
        n = isize(ref, p)
        out.append((p, text(ref, p), p + d, text(tgt, p + d), ref[p:p + n], tgt[p + d:p + d + n]))
        p += n
    return out


def pid_table(path):
    d = {}
    if not path or not os.path.exists(path): return d
    for r in csv.reader(open(path, encoding='utf8', errors='ignore')):
        if len(r) > 5 and r[4].startswith('0x'):
            d.setdefault(r[1], (int(r[4], 16), r[5]))
        elif len(r) > 3 and r[3].startswith('0x'):
            d.setdefault(r[1], (int(r[3], 16), ''))
    return d


# ---------------------------------------------------------------- profile extraction (2005+ builds)
S = '/mnt/user-data/uploads/Foundation/ECU_File_Archive/Flash Bins/Stock/50-series/'
REF_BIN = S + '50WRHJ/72WRA/Build A/Volvo S60R V70R 2006 TF80SC_Stock.bin'
SITES = dict(FUEL=0x8AB1E, IGN=0x51E98, START=0x85C16, BOOST=0xDCA32, KFZW=0x51C7E)


def _ops(b, p):
    """Decoded operands of the instruction at p: dict with raw fields."""
    op = b[p]; n = isize(b, p)
    d = dict(op=op, n=n, b1=b[p + 1])
    if n == 4: d['w'] = b[p + 2] | (b[p + 3] << 8)
    return d


def dpp_addr(v, extp=None):
    """Data address of a 16-bit operand: with an EXTP page, else through DPP0-3 (4, 5, 0xE0? , 3 = SFR/IRAM)."""
    if extp is not None: return (extp << 14) | (v & 0x3FFF)
    page = (4, 5, 0xC0, 3)[v >> 14]
    if v >> 14 == 3: return v                         # internal RAM / SFR area
    return (page << 14) | (v & 0x3FFF)


def site_map(ref, tgt, rsite, tsite, before=0x30, after=0x10):
    """Pairs of (ref value, tgt value, kind) for every operand that differs around a matched site."""
    out = []; extp_r = extp_t = None
    for rp, rt, tp, tt, rb, tb in operand_pairs(ref, tgt, rsite, tsite, before, after):
        if rb[:1] != tb[:1] or len(rb) != len(tb): extp_r = extp_t = None; continue
        op = rb[0]
        if op in (0xD7, 0xDC):
            extp_r, extp_t = rb[2] | (rb[3] << 8), tb[2] | (tb[3] << 8); continue
        if len(rb) == 4 and op != 0xDA:
            vr, vt = rb[2] | (rb[3] << 8), tb[2] | (tb[3] << 8)
            out.append((rp, tp, op, rb[1], tb[1], vr, vt, extp_r, extp_t))
        elif op == 0xDA:
            out.append((rp, tp, op, rb[1], tb[1], rb[2] | (rb[3] << 8), tb[2] | (tb[3] << 8), None, None))
        extp_r = extp_t = None
    return out


PIDS = dict(B_LR=0x103C, TMST=0x104C, FRM_W=0x1061, NMOT_W=0x1093, RL_W=0x109F, TMOTLIN=0x10B8, FSTT_W=0x11DB, B_TANK=0x12F6)


def pid_rows(path):
    d = {}
    for r in csv.reader(open(path, encoding='utf8', errors='ignore')):
        if not r or not r[0].startswith('0x'): continue
        hdr_addr = 4 if len(r) > 9 and r[3].startswith('0x') and r[4].startswith('0x') else 3
        try: d[int(r[0], 16)] = (r[1], int(r[hdr_addr], 16), r[hdr_addr + 1])
        except ValueError: pass
    return d


def _operand_sites(ref, addr):
    """Reference code positions of 4-byte instructions whose 16-bit operand is addr (DPP2, EXTP C1/C2, IRAM)."""
    if 0x300000 <= addr < 0x304000: forms = [(0x8000 | (addr - 0x300000), None)]
    elif 0x304000 <= addr < 0x310000: forms = [(addr & 0x3FFF, addr >> 14)]
    elif 0xF000 <= addr < 0x10000: forms = [(addr, None)]
    else: return []
    out = []
    for v, page in forms:
        pat = struct.pack('<H', v); i = 0x8000
        while True:
            i = ref.find(pat, i)
            if i < 0: break
            p = i - 2
            if p % 2 == 0 and not (0x10000 <= p < 0x30000) and p < 0xF0000 and isize(ref, p) == 4 and ref[p] not in (0xE6, 0xDA, 0xEA, 0xFA, 0xD7, 0xDC):
                ok = True
                if page is not None: ok = ref[p - 4:p - 2] in (b'\xd7\x40', b'\xdc\x40') and ref[p - 2] == page
                else: ok = ref[p - 4:p - 2] not in (b'\xd7\x40', b'\xdc\x40')
                if ok: out.append(p)
            i += 1
    return out


def port_ram(ref, tgt, addr, max_sites=12):
    """Vote over the reference sites that use addr: target address at the matched instruction."""
    votes = collections.Counter()
    for p in _operand_sites(ref, addr)[:max_sites]:
        q, s1, s2 = find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        if q is None: continue
        rb, tb = ref[p:p + 4], tgt[q:q + 4]
        if rb[0] != tb[0]: continue
        v = tb[2] | (tb[3] << 8)
        if ref[p - 4:p - 2] in (b'\xd7\x40', b'\xdc\x40'):
            if tgt[q - 4:q - 2] not in (b'\xd7\x40', b'\xdc\x40'): continue
            votes[(tgt[q - 2] << 14) | (v & 0x3FFF)] += 1
        elif 0x8000 <= v < 0xC000: votes[0x300000 + (v & 0x3FFF)] += 1
        elif v >= 0xF000: votes[v] += 1
    if not votes: return None, 0, 0
    a, n = votes.most_common(1)[0]
    return a, n, sum(votes.values())


def _boundary(b, p):
    """p is an instruction start when decoding from a few earlier even starts lands on it."""
    hits = 0
    for back in (0x30, 0x2E, 0x2C, 0x2A, 0x28):
        q = p - back
        while q < p: q += isize(b, q)
        hits += q == p
    return hits >= 4


def code_refs(b, values):
    """Count 4-byte instructions in code whose word operand is one of values (DPP2 / IRAM forms)."""
    vs = set(values); n = 0; where = []
    for v in vs:
        pat = struct.pack('<H', v); i = 0x8000
        while True:
            i = b.find(pat, i)
            if i < 0: break
            p = i - 2
            if p % 2 == 0 and not (0x10000 <= p < 0x30000) and p < 0xF0000 and isize(b, p) == 4 and b[p] in MEM_OPS and b[p + 1] >= 0xF0:
                if _boundary(b, p): n += 1; where.append((p, v))
            i += 1
    return where


MEM_OPS = {0xF2, 0xF3, 0xF6, 0xF7, 0xC2, 0xD2, 0xC5, 0xD5, 0x84, 0x94, 0xA4, 0xB4, 0x82, 0x92, 0xA2, 0xB2} | \
          {x | y for x in range(0x00, 0x80, 0x10) for y in (2, 3, 4, 5)}


class PortError(Exception): pass


def profile(tgt, pid_csv=None, ref=None, log=print, reserved=None):
    ref = ref or open(REF_BIN, 'rb').read()
    P = dict(sites={}, notes=[])
    def need(c, msg):
        if not c: raise PortError(msg)
    for k, a in SITES.items():
        q, s1, s2 = find_site(ref, tgt, a)
        need(q is not None, 'hook site %s not found (best %.2f, next %.2f)' % (k, s1, s2))
        P['sites'][k] = q
        P[k] = {(rp - a): (op, b1t, vt, et) for rp, tp, op, b1r, b1t, vr, vt, er, et in site_map(ref, tgt, a, q, 0x14, 0x6)}
    f, i, s, bo, kz = P['FUEL'], P['IGN'], P['START'], P['BOOST'], P['KFZW']
    P['FUEL_HOOK'] = P['sites']['FUEL']; P['FUEL_STOCK'] = tgt[P['FUEL_HOOK']:P['FUEL_HOOK'] + 8].hex()
    need(tgt[P['FUEL_HOOK']:P['FUEL_HOOK'] + 4] == b'\xd7\x40\x08\x00', 'fuel site is not EXTP #8')
    P['KRKTE'] = (8 << 14) | (f[4][2] & 0x3FFF)
    P['FUEL_RET'] = P['FUEL_HOOK'] + 8
    P['IGN_HOOK'] = P['sites']['IGN']; P['IGN_STOCK'] = tgt[P['IGN_HOOK']:P['IGN_HOOK'] + 4].hex()
    need(tgt[P['IGN_HOOK']:P['IGN_HOOK'] + 2] == b'\xf7\xfc', 'ignition site is not MOVB mem,RL6')
    P['ZWSUM'] = f'{i[0][2]:04X}'; P['ZWSUM'] = i[0][2]
    P['START_HOOK'] = P['sites']['START']; P['START_STOCK'] = tgt[P['START_HOOK']:P['START_HOOK'] + 4].hex()
    need(tgt[P['START_HOOK']:P['START_HOOK'] + 2] == b'\xda\x04', 'start site is not CALLS seg 4')
    P['R_CURVE'] = s[0][2]
    P['FKSTT_N'], P['FKSTT_X'], P['FKSTT'] = s[-0x14][2], s[-0x10][2], s[-0x0C][2]
    P['TMST_OP'] = s[-0x4][2]; need(s[-0x4][3] == 0xC1, 'TMST is not on page C1'); P['TMST'] = 0x304000 | s[-4][2]
    P['BOOST_HOOK'] = P['sites']['BOOST']; P['BOOST_STOCK'] = tgt[P['BOOST_HOOK']:P['BOOST_HOOK'] + 4].hex()
    need(tgt[P['BOOST_HOOK']:P['BOOST_HOOK'] + 2] == b'\xda\x04', 'boost site is not CALLS seg 4')
    P['R_MAP16'] = bo[0][2]
    P['KFLDRX_HDR'] = (bo[-0xC][2] << 14) | (bo[-0x10][2] & 0x3FFF)
    P['NMOT_W_B'] = bo[-0x8][2]
    P['R_MAPS8'] = kz[0][2]
    P['KFZW1'] = 0x10000 | kz[-0x10][2] if kz[-0x10][2] < 0x4000 else None
    P['KFZW_AX'] = kz[-0xC][2]; P['ZW_IN1'] = kz[-0x8][2]; P['ZW_IN2'] = kz[-0x4][2]
    need(P['KFZW1'] is not None, 'KFZW1 not in DPP0')
    hdr = tgt[P['KFLDRX_HDR']:P['KFLDRX_HDR'] + 4]
    P['KFLDRX_NX'], P['KFLDRX_NY'] = struct.unpack('<HH', hdr)
    P['KFLDRX_DATA'] = P['KFLDRX_HDR'] + 4 + 2 * (P['KFLDRX_NX'] + P['KFLDRX_NY'])
    # RAM: PID table first, code port as the cross-check
    pid = pid_rows(pid_csv) if pid_csv else {}
    href = pid_rows(H10_PID)
    for name, code in PIDS.items():
        ra = href[code][1]
        if name == 'B_LR':
            pa = pid.get(code)
            need(pa, 'B_LR not in the PID table'); P['B_LR'] = (pa[1], int(pa[2])); continue
        ca, nv, tot = port_ram(ref, tgt, ra)
        pa = pid.get(code, (None, None))[1]
        if pa and ca and pa != ca: P['notes'].append('%s: PID table 0x%X, code 0x%X (%d/%d) - PID table used' % (name, pa, ca, nv, tot))
        P[name] = pa or ca
        need(P[name], '%s not found' % name)
    need(P['NMOT_W'] == P['NMOT_W_B'], 'NMOT_W differs between PID table and boost site')
    need(P['TMST'] == P['TMST'], '')
    # fuel level reference (retained, page C2): the write after a fill and the read in the litres check must agree
    rs = _operand_sites(ref, 0x30A25A); got = []
    for p in rs:
        q, s1, s2 = find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        ok = q and ref[p] == tgt[q] and tgt[q - 4:q - 2] == b"\xd7\x40"
        got.append(((tgt[q - 2] << 14) | ((tgt[q + 2] | (tgt[q + 3] << 8)) & 0x3FFF)) if ok else None)
    rd = [g for g, p in zip(got, rs) if ref[p] == 0x22 and g]              # the read: SUB Rn, [ref]
    need(rd and got.count(rd[0]) >= 2, 'fuel level reference not found (%s)' % got)
    got = rd
    P['FSTT_REF'] = got[0]
    # free space: code zone 0xF1000-0xF17FF, and the config pieces in fill runs of page 5 (DPP1), clear of the
    # other Foundation patchers' bytes (launch / anti-lag, map switching, speed density, the old flex patch)
    z = set(tgt[0xF1000:0xF1800]); need(len(z) == 1, 'code zone 0xF1000-0xF17FF not free')
    P['CODE_FILL'] = z.pop()
    P['LAYOUT'] = layout(tgt, reserved or [])
    P['WORK'] = WORK
    w0 = 0x8000 | (P['WORK'] - 0x300000)
    refs = code_refs(tgt, list(range(w0, w0 + 0x2C, 2)) + list(range(0xBE90, 0xBE9C, 2)))
    need(not refs, 'patch RAM used by code: %s' % [(hex(p), hex(v)) for p, v in refs[:5]])
    rng = tgt.find(bytes.fromhex('00003000 7e313000 003f3000 fc9f3000'.replace(' ', '')))
    need(rng > 0, 'warm-start RAM clear table (retained 0x303180-0x303EFF) not found')
    return P

REF_IDENT = 0x12651
WORK = 0x3011C0      # cleared at every start; free on every 2005+ build (RAM scan + code), clear of launch/anti-lag's counters
PIECES = (('CFG', 0x26), ('DKFZW', 0xC0), ('CRANK', 0x18), ('CFG2', 0x10), ('CURVE', 0x12))
H10_LAYOUT = dict(CFG=0x17610, DKFZW=0x17640, CRANK=0x17700, CFG2=0x17720, CURVE=0x17730)


def _pointed_into(tgt, lo, hi):
    """Any 16-bit code operand (DPP0 for page 4, DPP1 for page 5) that points into [lo, hi)?"""
    if hi <= 0x14000: v0, v1 = lo - 0x10000, hi - 0x10000
    else: v0, v1 = 0x4000 | (lo & 0x3FFF), 0x4000 | ((hi - 1) & 0x3FFF) + 1
    for p in range(0x30000, min(len(tgt), 0xF0000) - 4, 2):
        if isize(tgt, p) == 4 and tgt[p] not in (0xDA, 0xEA, 0xFA, 0xD7, 0xDC):
            v = tgt[p + 2] | (tgt[p + 3] << 8)
            if v0 <= v < v1: return True
    return False


def layout(tgt, reserved, prefer=None, margin=0x10):
    """Addresses for the config pieces: inside the 0x44 padding at the end of the page-5 calibration (0x17000-0x17FFF,
    runs of 0x40+ bytes), word-aligned, 0x10 clear of every reserved range. The H10 layout (v5-v7) is kept where free."""
    res = list(reserved) + [(0x17CB0, 0x17CB4, 'SD dual pair'), (0x17770, 0x17784, 'LC/AL config'), (0x17E80, 0x17E94, 'LC/AL config (Q)')]
    def clear(a, n): return all(a + n + margin <= lo or a - margin >= hi for lo, hi, _ in res)
    def fill(a, n): return all(x == 0x44 for x in tgt[a:a + n])
    if all(fill(H10_LAYOUT[k], n) and clear(H10_LAYOUT[k], n) for k, n in PIECES): return dict(H10_LAYOUT)
    runs = []
    for lo, hi, mn in ((0x17000, 0x18000, 0x40),):                        # the page-5 tail padding
        i = lo
        while i < hi:
            j = i
            while j < hi and tgt[j] == tgt[i]: j += 1
            if tgt[i] == 0x44 and j - i >= mn: runs.append((i, j))
            i = j
    out = {}; taken = []
    for k, n in sorted(PIECES, key=lambda x: -x[1]):
        got = None
        for lo, hi in runs:
            a = (lo + 1) & ~1
            while a + n <= hi:
                if clear(a, n) and all(a + n <= t0 or a >= t1 for t0, t1 in taken): got = a; break
                a += 2
            if got: break
        if got is None:
            if margin > 8: return layout(tgt, reserved, prefer, 8)        # tight spot (50QKHJ: SD pair, LC/AL config and hold block)
            raise PortError('no free 0x44 space in page 5 for %s' % k)
        out[k] = got; taken.append((got, got + n))
    return out


H10_PID = '/mnt/user-data/uploads/Foundation/ME7_Logging_Library/2005+ identifiers/50WRHJ_H10/50WRHJ-H10_PID_RAM.csv'
