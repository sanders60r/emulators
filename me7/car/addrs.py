"""Address table of the virtual car for any ME7 software.

The virtual car was built on 50GPHJ. For another software, every address it uses is found by
the code that uses it (addrport.Porter: the same instructions in the target, its operand read
back). Results are cached in car/addrcache/<md5>.json.

    A = addrs.for_flash(flash)    # {name: address}, plus (word, bit) for the bit flags
"""
import os, sys, json, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import addrport, alignport

REF_SW = '50GPHJ'
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, 'addrcache')
REF = dict(addrport.CAR); REF.update(addrport.CAR_BITS)
# 50GPHJ: LSU Ri input (lsu_ri) and the heater outputs (B_HSVE / B_HSHE, software PWM bits)
REF.update(LSU_RI=dict(word=12, gain=0x5DA4, off=0x5DDC, target=0x5DD4),
           HEAT_LSU=(0xFD2E, 8), HEAT_POST=(0xFD2E, 6), NSOL_W=0x3024C6)
# Arrays: (reference base, element count, element bytes). The base is voted over all elements.
ARRAYS = dict(BANK2=(0xF52E, 16, 2))     # second analog bank words (ADDAT format), carsim.BANK2
REF.update({k: v[0] for k, v in ARRAYS.items()})
_ref_flash = None
ALIGN_MIN = 0.90      # share right on held-back PID names before the alignment is used


def _ref():
    global _ref_flash
    if _ref_flash is None:
        _ref_flash = open(addrport.catalog.B(REF_SW), 'rb').read()
    return _ref_flash


# Virtual-car names that are VIDA / A2L names in the PID tables: the table is ground truth there.
PID_NAMES = ('TMOT', 'FR_W', 'LAMSONI_W', 'LDTVM', 'RL_W', 'MSHFM_W', 'NMOT_W', 'RLSOL_W', 'PLSOL_W',
             'ZWOUT', 'WDKBA_W', 'RLMAX_W', 'MSDK_W', 'MIFA_W', 'KUSVKFT_W', 'TANWRHFE', 'TANWRHFA',
             'B_LRNWS', 'B_PHADA', 'UDSVD_W', 'VKR_1')
PID_BITS = ('B_ECULOCK', 'B_NWS')


def software_name(flash):
    """The software's name from its ident block ('50GPHJ.a2l' -> '50GPHJ'), as Antler reads it."""
    import re
    m = re.search(rb'([0-9A-Za-z]{6}(?:[-_][0-9A-Za-z]{2})?)\.[aA]2[lL]', flash)
    sw = m.group(1).decode().upper() if m else None
    if sw == '50WRHJ':
        # 50WRHJ comes in code builds with their own RAM layout and PID table; the Volvo ident
        # names the build (///70195H10/ -> 50WRHJ-H10), as Antler picks its logging file
        b = re.search(rb'///70195([0-9A-Z]{2,4})/', flash[0x10000:0x20000])
        if b: sw = '50WRHJ-' + b.group(1).decode()
    return sw


def tmot_curve2(f, t1):
    """The other coolant-sensor curve near t1: count word 20, 20 rising axis words starting above
    100 and ending below 1024, 20 value words. Nearest one wins."""
    import struct
    for d in sorted(range(-0x200, 0x202, 2), key=abs):
        b = t1 + d
        if not d or b < 0 or b + 82 > len(f): continue
        if struct.unpack_from('<H', f, b)[0] & 0xFF != 20: continue
        ax = struct.unpack_from('<20H', f, b + 2)
        if ax[0] > 100 and ax[-1] < 1024 and all(ax[i] < ax[i + 1] for i in range(19)): return b
    return None


def _pid(sw):
    import csv
    out = {}
    try:
        p = addrport.catalog.X(sw) + '_PID_RAM.csv'
    except Exception:
        return out
    if not os.path.exists(p): return out
    ac = 3                                      # address column; the 50WRHJ-H10 table has a Jump column before it
    for r in csv.reader(open(p, encoding='utf8', errors='ignore')):
        if r and r[0] == 'PID' and 'Address' in r:
            ac = r.index('Address'); continue
        if len(r) > ac + 1 and r[ac].startswith('0x'):
            a = int(r[ac], 16)
            out.setdefault(r[1], (a, int(r[ac + 1])) if r[ac + 1].strip().isdigit() else a)
    return out


def bank_base(f):
    """(address, words) of the second analog bank: the function that unpacks it reads it as a run
    of MOV Rn, mem (F2 Fn lo hi) whose address rises by 2 every 8-16 bytes. 0xF52E / 15 words on
    50GPHJ, 0xF52C on 50GSHJ, 0xF526 on 40GPHJ, 0x300212 / 14 on 40LRHJ, 0x300228 / 16 on 20FWHJ."""
    pos = [i for i in range(0x8000, len(f) - 4, 2)
           if f[i] == 0xF2 and f[i + 1] >> 4 == 0xF and not (0x10000 <= i < 0x30000)]
    val = {i: f[i + 2] | f[i + 3] << 8 for i in pos}
    S = set(pos); best = None
    for i in pos:
        v = val[i]
        if not (0x8000 <= v < 0xC000 or 0xF000 <= v < 0xFE00): continue
        n = 1; j = i
        while True:
            nx = [k for k in range(j + 8, j + 18, 2) if k in S and val[k] == v + 2 * n]
            if not nx: break
            j = nx[0]; n += 1
        if n >= 12 and (best is None or n > best[1]):
            best = (v, n)
    if best is None: return None
    v, n = best
    return (0x300000 + (v & 0x3FFF) if v < 0xC000 else v), n


def unpack_dest(f, base, k):
    """Where the second bank's word k is copied to by the unpack routine (MOV Rn,[word];
    ...; MOV [copy],Rn), as a DPP2 / internal-RAM operand, or None."""
    import re
    r = (0x8000 | (base + 2 * k - 0x300000)) if base >= 0x300000 else base + 2 * k
    for q in re.finditer(re.escape(bytes([r & 0xFF, r >> 8])), f):
        i = q.start()
        if i % 2 == 0 and i >= 0x30000 and f[i - 2] == 0xF2:
            for t in range(i + 2, i + 14, 2):
                if f[t] == 0xF6: return f[t + 2] | f[t + 3] << 8
    return None


def bank_ranges(f, base, n):
    """Range checks on second-bank words (1999-2002 builds: 10MMHJ word 2 at 0x3FE1C ->
    [8C12] -> byte [86D9] at 0x64430, checked 23..213 at 0x32D40 -> SFPBREMS). Pattern: MOV
    R4,[copy]; SHR R4,#2; MOVB [b],RL4, then MOVB RLn,[b]; ... CMPB RLn,[lo] ... CMPB RLn,[hi]
    within 0x40 bytes, the low test taken on cc_NC and the high on cc_ULE. Returns {k: [lo, hi]} in 8-bit units (raw >> 2), lo < hi."""
    import re
    out = {}
    ph = lambda v: 0x10000 + v if v < 0x4000 else None
    for k in range(n):
        src = unpack_dest(f, base, k)
        if src is None: continue
        for q in re.finditer(re.escape(bytes([0xF2, 0xF4, src & 0xFF, src >> 8, 0x7C, 0x24, 0xF7, 0xF8])), f):
            i = q.start()
            if i % 2: continue
            b = f[i + 8] | f[i + 9] << 8
            for r in re.finditer(re.escape(bytes([b & 0xFF, b >> 8])), f):
                j = r.start() - 2
                if j % 2 or f[j] != 0xF3 or f[j + 1] >> 4 != 0xF: continue
                reg = f[j + 1]; cmps = []
                for t in range(j + 4, j + 0x40, 2):
                    want = (0x9D, 0xFD)[len(cmps)] if len(cmps) < 2 else None   # JMPR cc_NC / cc_ULE
                    if want and f[t] == 0x43 and f[t + 1] == reg and f[t + 4] == want:
                        a = ph(f[t + 2] | f[t + 3] << 8)
                        if a is not None and a < len(f): cmps.append(f[a])
                if len(cmps) >= 2 and cmps[0] < cmps[1]:
                    out[k] = [cmps[0], cmps[1]]; break
            if k in out: break
    return out


def pvdk_conv_old(f, bank):
    """Boost-sensor conversion of the -2004 builds: MOV Rg,[gain]; MOV Rr,[UDSL]; SHL Rr,#5;
    MULU Rr,Rg; then the product >> 14, + [offset], in 0.0390625 mbar. 40LRHJ: gain 0x170B2, offset 0x170B4, raw 390 =
    1013 mbar. Returns (gain address, offset address, shift) or None."""
    ph = lambda v: 0x10000 + v if v < 0x4000 else 0x14000 + (v & 0x3FFF) if v < 0x8000 else None
    src = unpack_dest(f, *bank[:1], 10) if bank else None      # boost = second-bank word 10
    for i in range(0x30000, len(f) - 40, 2):
        if f[i] != 0x5C or f[i + 1] >> 4 != 5 or f[i + 2] != 0x1B: continue
        rr = f[i + 1] & 0x0F
        if f[i + 3] >> 4 != rr: continue
        rg = f[i + 3] & 0x0F
        if f[i - 4:i - 2] != bytes([0xF2, 0xF0 | rr]) or f[i - 8:i - 6] != bytes([0xF2, 0xF0 | rg]): continue
        if src is not None and (f[i - 2] | f[i - 1] << 8) != src: continue
        g = ph(f[i - 6] | f[i - 5] << 8)
        tail = f[i + 4:i + 24]
        # the product is taken >> 14 on every build seen (40LRHJ SHL/SHR/OR; 50QFHJ's ADD/ADDC
        # form too: >> 15 there read 2026 mbar at key-on)
        shift = 14
        for q in range(i + 4, i + 40, 2):
            if f[q:q + 2] == b'\xf2\xf4':
                o = ph(f[q + 2] | f[q + 3] << 8)
                if g and o: return g, o, shift
                break
    return None


def heaters(f, base, n):
    """Oxygen-sensor heater feedback words in the second bank of the -2004 builds: [(word k,
    (state word, bit))]. The bank word's unpacked copy goes >> 2 into a byte (MOV Rn,[copy];
    SHR Rn,#2; MOVB [x],RLn), and the heater diagnosis reads that byte right after testing the
    heater's on/off state bit (JB/JNB state; JB/JNB ...; MOVB RL4,[x]). 40LRHJ: word 12 (UHSV),
    FD2C.9. With the heater off the low-side line reads battery, on it reads low (0x8CDD0)."""
    import re
    enc = lambda a: (0x8000 | (a - 0x300000)) if a >= 0x300000 else a
    bit = lambda o: 0xFD00 + 2 * o if o < 0x80 else 0xFF00 + 2 * (o - 0x80)
    out = []
    for k in range(n):
        r = enc(base + 2 * k); dest = None
        for q in re.finditer(re.escape(bytes([r & 0xFF, r >> 8])), f):
            i = q.start()
            if i % 2 == 0 and i >= 0x30000 and f[i - 2] == 0xF2:
                for t in range(i + 2, i + 14, 2):
                    if f[t] == 0xF6: dest = f[t + 2] | f[t + 3] << 8; break
                if dest: break
        if not dest: continue
        m = -1
        for reg in range(16):
            pat = bytes([0xF2, 0xF0 | reg, dest & 0xFF, dest >> 8, 0x7C, 0x20 | reg])
            m = f.find(pat, 0x30000)
            while m >= 0 and f[m + 6] != 0xF7: m = f.find(pat, m + 1)
            if m >= 0: break
        if m < 0: continue
        x = f[m + 8] | f[m + 9] << 8
        for q in re.finditer(re.escape(bytes([0xF3, 0xF8, x & 0xFF, x >> 8])), f):
            j = q.start()
            if j % 2 or j < 8: continue
            a, b = f[j - 8:j - 4], f[j - 4:j]
            if a[0] in (0x8A, 0x9A) and b[0] in (0x8A, 0x9A):
                out.append([k, [bit(a[1]), a[3] >> 4]]); break
    return out


def bank_copies(f, base, n):
    """{word k: 16-bit address of its masked copy}: MOV Rn,[bank+2k]; AND Rn,#3FF; MOV [copy],Rn
    (50GPHJ 0x3FEAE: word 12 0xF546 -> [993E] = 0x30193E)."""
    import re
    out = {}
    for k in range(n):
        a = base + 2 * k
        if a >= 0x300000: a = 0x8000 | (a - 0x300000)
        for m in re.finditer(re.escape(bytes([0xF2])) + b'[\xF0-\xFF]' + re.escape(bytes([a & 0xFF, a >> 8])), f):
            i = m.start(); r = f[i + 1]
            if i % 2 or f[i + 4:i + 6] != bytes([0x66, r]) or f[i + 8] != 0xF6 or f[i + 9] != r: continue
            out[k] = f[i + 10] | f[i + 11] << 8; break
    return out


def lsu_ri_all(f, base, n):
    """Wideband (LSU) internal-resistance inputs of the 2005+ G builds: each CJ125's Ri output is a
    second-bank word. 50GPHJ 0x698C2: A72C = ((word - [5DDC]) >> 1) * [5DA4] >> 8 (raw Ri), and
    0x699F2 compares it with the hot-sensor value [5DD4] (2112). 60GPHJ has the same code twice,
    other registers: 0x6CBCE word 12 -> A7F4, 0x6CECE word 13 -> A7F2, both against [5D12].
    Returns a list of dict(word, gain, off, target) in code order (the bank word and the three
    calibration words, 16-bit, DPP1-relative; Car reads them through the ECU's DPP1)."""
    import re
    u = lambda b: b[0] | b[1] << 8
    words = {v: k for k, v in bank_copies(f, base, n).items()}
    out = []
    # MOV Ra,[gain]; MOV Rb,[copy]; MOV Rc,#0; MOV Rd,[off]; MOV Re,#0; SUB Rb,Rd
    for m in re.finditer(rb'\xF2([\xF0-\xFF])(..)\xF2([\xF0-\xFF])(..)\xE0[\x00-\x0F]\xF2([\xF0-\xFF])(..)\xE0[\x00-\x0F]\x20(.)', f, re.S):
        if m.start() % 2 or u(m.group(4)) not in words: continue
        rb_, rd_ = m.group(3)[0] & 15, m.group(5)[0] & 15
        if m.group(7)[0] != (rb_ << 4 | rd_): continue
        # the raw Ri store: MOV [raw],Rx within the next 0x80 bytes
        st = re.compile(rb'\xF6[\xF0-\xFF](..)', re.S)
        raw = None
        for q in st.finditer(f, m.end(), m.end() + 0x80):
            if q.start() % 2 == 0 and u(q.group(1)) >= 0x8000: raw = q.group(1); break
        if raw is None: continue
        # the hot-sensor comparison: MOV Ra,[target]; MOV Rb,#0; MOV Rc,[raw]; MOV Rd,#0; SUB Ra,Rc
        t = re.compile(rb'\xF2[\xF0-\xFF](..)\xE0[\x00-\x0F]\xF2[\xF0-\xFF]' + re.escape(raw) + rb'\xE0[\x00-\x0F]\x20', re.S).search(f, m.end(), m.end() + 0x200)
        if not t: continue
        out.append(dict(word=words[u(m.group(4))], gain=u(m.group(2)), off=u(m.group(6)), target=u(t.group(1))))
    seen = set(); res = []
    for d in out:
        if d['word'] not in seen: seen.add(d['word']); res.append(d)
    return res


def lsu_ri(f, base, n):
    """First wideband sensor of lsu_ri_all, or None (other builds: no such code)."""
    r = lsu_ri_all(f, base, n)
    return r[0] if r else None


def lsu2_inputs(f, pid):
    """Second wideband (60GPHJ / 60GSHJ): its UA ADC channel and its lambda / controller words.
    The ADC copy code reads MOV Rx,[result]; AND Rx,#3FF; MOV [UULSUV_W / UULSUV2_W],Rx (60GPHJ
    0x3FEF0: F2C8 -> UULSUV_W, F2CC -> UULSUV2_W). The results sit at descending addresses and
    UULSUV_W is channel 6, so UULSUV2_W is 6 - (F2CC - F2C8) / 2 = 4 (checked on the bench)."""
    import re
    def src(name):
        v = pid.get(name)
        if not isinstance(v, int) or not 0x300000 <= v < 0x304000: return None
        t = 0x8000 | (v - 0x300000)
        m = re.search(rb'\xF2([\xF0-\xFF])(..)\x66[\xF0-\xFF]\xFF\x03\xF6[\xF0-\xFF]' + re.escape(bytes([t & 0xFF, t >> 8])), f, re.S)
        return m.group(2)[0] | m.group(2)[1] << 8 if m else None
    a, b = src('UULSUV_W'), src('UULSUV2_W')
    if a is None or b is None or (b - a) % 2: return None
    ch = 6 - (b - a) // 2
    if not 0 <= ch < 16 or ch == 6: return None
    if not all(isinstance(pid.get(n), int) for n in ('LAMSONI2_W', 'FR2_W')): return None
    return dict(ch=ch, LAMSONI_W=pid['LAMSONI2_W'], FR_W=pid['FR2_W'])


def nsol_w(f, pid):
    """Idle speed target, word (x0.25 rpm), of the builds whose PID table has no NSOL byte (2005+
    G builds): the idle controller (calc_DMLLR_W, 60GPHJ 0x539E2) starts with MOV R8,[nsol_w];
    SUB R8,[nmot_w], and stores DMLLR_W within the next 0x200 bytes. 60GPHJ 0x3024E2, 50GPHJ
    0x3024C6 (~795 rpm warm). None if not found."""
    import re
    nw, dm = pid.get('NMOT_W'), pid.get('DMLLR_W')
    if not isinstance(nw, int) or not isinstance(dm, int) or not 0x300000 <= dm < 0x304000: return None
    t = bytes([nw & 0xFF, (nw >> 8) & 0xFF]); d = 0x8000 | (dm - 0x300000)
    st = re.compile(rb'\xF6[\xF0-\xFF]' + re.escape(bytes([d & 0xFF, d >> 8])))
    for m in re.finditer(rb'\xF2([\xF0-\xFF])(..)\x22([\xF0-\xFF])' + re.escape(t), f, re.S):
        if m.start() % 2 or m.group(1) != m.group(3): continue
        if st.search(f, m.end(), m.end() + 0x200):
            return 0x300000 + ((m.group(2)[0] | m.group(2)[1] << 8) & 0x3FFF)
    return None


def eculock_bit(f):
    """Immobiliser lock bit, from the injector cut it causes: calc_EVZ_AUSTOT ORs 0x80 into the
    cut-reason byte while the lock bit is set (40LRHJ 0x7EC52: JNB FD52.11; MOVB RL4,#80H;
    ORB [973C],RL4) and writes EVZ_AUSTOT = FF while that byte is non-zero (MOVB RL4,[973C];
    CMPB RL4,#0; JMPR; MOVB [EVZ_AUSTOT],ONES). Agrees with the PID table's B_ECULOCK on every
    build that names it (50G*, 40G*, 60G*). (word, bit), or None when not found or ambiguous."""
    import re
    found = set()
    for m in re.finditer(rb'\xF3[\xF0-\xFF](..)\x49[\x80-\x8F]\xFD.\xF7\x8F(..)', f, re.S):
        if m.start() % 2: continue
        for q in re.finditer(rb'\x9A(.).([\x00-\xF0])\xE7[\xF0-\xFF]\x80\x00\x75[\xF0-\xFF]' + re.escape(m.group(1)),
                             f[max(0, m.start() - 0x80):m.start()], re.S):
            w = q.group(1)[0]
            found.add((0xFD00 + 2 * w if w < 0x80 else 0xFF00 + 2 * (w - 0x80), q.group(2)[0] >> 4))
    return found.pop() if len(found) == 1 else None


def coolant_curves(f, tmotlin):
    """Coolant linearisation of the 40L-style builds: TMOTLIN = curve[set][raw >> 8](raw & 0xFF),
    eight byte curves (16 axis + 16 value bytes each, looked up by 0x40F9A on 40LRHJ), the set
    chosen by a range bit (FD50.14 on 40LRHJ: JB bit -> the hot set). Found from the code that
    writes TMOTLIN: MOV R12,#curve; MOV R13,#page; MOVBZ R14,[low byte]; CALLS; MOVB [TMOTLIN],RL4,
    in the order case 1, 2, 3, 0 for each set. Returns {'bit': [w, b], 'cold': [q0..q3],
    'hot': [q0..q3]} (physical curve addresses) or None."""
    if not tmotlin or not (0x300000 <= tmotlin < 0x304000): return None
    t = 0x8000 | (tmotlin - 0x300000)
    store = bytes([0xF7, 0xF8, t & 0xFF, t >> 8])
    sites = []
    i = f.find(store, 0x30000)
    while i >= 0:
        # ... MOV R12,#curve (E6 FC lo hi); MOV R13,#page (E0 pD, or E6 FD pp 00);
        #     MOVBZ R14,[x] (C2 FE lo hi); CALLS (DA ..); MOVB [TMOTLIN],RL4
        if i % 2 == 0 and f[i - 4] == 0xDA and f[i - 8] == 0xC2:
            pg = None
            if f[i - 10] == 0xE0 and f[i - 9] & 0x0F == 0x0D and f[i - 14:i - 12] == b'\xe6\xfc':
                pg, j = f[i - 9] >> 4, i - 14
            elif f[i - 12:i - 10] == b'\xe6\xfd' and f[i - 16:i - 14] == b'\xe6\xfc':
                pg, j = f[i - 10], i - 16
            if pg is not None:
                sites.append((i, (pg << 14) + (f[j + 2] | f[j + 3] << 8)))
        i = f.find(store, i + 1)
    for a in range(len(sites) - 7):
        grp = sites[a:a + 8]
        if grp[-1][0] - grp[0][0] > 0x100: continue
        bit = None
        for q in range(grp[0][0] - 0x30, grp[0][0], 2):
            if f[q] == 0x8A:
                o = f[q + 1]; bit = [0xFD00 + 2 * o if o < 0x80 else 0xFF00 + 2 * (o - 0x80), f[q + 3] >> 4]
        if bit is None: continue
        c = [x for _, x in grp]
        return {'bit': bit, 'cold': [c[3], c[0], c[1], c[2]], 'hot': [c[7], c[4], c[5], c[6]]}
    return None


# Hand-checked addresses per software, applied over the ported table (code read in the 20FWHJ
# disassembly, ME7_Disasm/builds/20FWHJ; see VIRTUAL_CAR_20FWHJ.md). None = the ported address was
# wrong and the car must leave that piece out. The 20FWHJ port put B_LRNWS on 0x3007B9 (injector
# power-stage fault bits SFPEV1..5, 0x561E2), VEHCFG on 0x3046D0 (a config byte from 0x1982D),
# PLSOL_W on 0x3020F2 (cruise-control speed target, 0x738A4) and DVE_DUTY on AHKTKI_W.
SW_OVERRIDES = {
    '20FWHJ': dict(B_LRNWS=None, B_PHADA=None, PHADA2=None, VEHCFG=None, DVE_DUTY=None, DVE_SOLL=None,
                   PVDKDS_W=0x3022EA,
                   # emulator lock bit (Alex approved 17 Dec 2026, bench only): FD66.4, set/cleared from 0x30A009 at
                   # 0x61B78; while set FD58.10 cuts all injectors (0x3007C0 = 5 at 0x5628C). Car.OVERRIDES holds it 0.
                   B_ECULOCK=(0xFD66, 4),
                   # load / boost path (20FWHJ code): plsol_w 0x301FF2 (0x6AD6A, PLSOL byte = >> 8),
                   # rlsol_w 0x300BD8 (calc_rlsol_w 0x2F3DA..), rlmax_w 0x3010AC (0x46E3C..),
                   # wped_w 0x300A4C (0x24DCC..)
                   PLSOL_W=0x301FF2, RLSOL_W=0x300BD8, RLMAX_W=0x3010AC, WPED_W=0x300A4C,
                   # filling line of the pressure model (sub_049702): ps = rl / fupsrl + pirg;
                   # fupsrl 0x30488A (x 0.3 / 65536 %/hPa), pirg 0x304890 (/ 25.6 hPa). Bench idle:
                   # 26.51 / 0.07963 + 99.8 = 432.7 against PS_W 432.8. Not in the PID table.
                   FUPSRL_W=0x30488A, PIRG_W=0x304890, RL_HFM=0x301FAE,
                   # O2 heater low-side feedback (Car.feed_heaters): bank word 0 -> UHSV 0x3006FE (0x45BA2),
                   # front heater bit FD3C.13 (0x41244), checked at 0x63F52.. (on: < 184 [0xD053], off:
                   # > 120 [0xD052] -> SFPHSV); word 2 -> UHSH 0x3006FC, rear heater FD3E.0 (0x41534),
                   # checked at 0x639B8.. (0x19C02 / 0x19C03 -> SFPHSH). The code search took FFE8.0.
                   HEATERS=[[0, [0xFD3C, 13]], [2, [0xFD3E, 0]]],
                   # boost sensor ch14 -> UDSL_W 0x3001F6 (0x2A3C2) -> 0x77F00: PVDKDS_W 0x3022EA =
                   # sat((u << 5) x DSVDGRAD [0x15474] >> 14) + DSVDOFS [0x15476, signed], 0.0390625 mbar
                   PVDK_OLD=[0x15474, 0x15476, 14],
                   # coolant on ch1: calc_WTMOT 0x44806 / 0x448AE, raw >> 8 picks one of four byte
                   # curves (page 6), range byte 0x30103A (0 = cold set, pull-up FDA8.2 on; 1 = hot
                   # set, switched at TMPUPON 0xCA21 / back at TMPUPOFF 0xCA20); WTMOT -> TMOTLIN
                   COOLANT_CURVES={'bit': [0x30103A, 0], 'cold': [0x18832, 0x18853, 0x18874, 0x18895],
                                   'hot': [0x188B6, 0x188D7, 0x188F8, 0x18919]}),
}


def for_flash(flash, log=None):
    """Address table for this flash image, with this software's hand-checked overrides."""
    A = _for_flash(flash, log)
    ov = SW_OVERRIDES.get(A.get('_software') or '')
    if ov:
        A = dict(A); A.update(ov)
    return A


def _for_flash(flash, log=None):
    """Address table for this flash image. 50GPHJ itself (same code area) gets the reference."""
    ref = _ref()
    if flash[0x8000:0x10000] == ref[0x8000:0x10000] and flash[0x30000:0xE0000] == ref[0x30000:0xE0000]:
        return dict(REF)                       # 50GPHJ code (any calibration): the reference table
    key = hashlib.md5(flash[0x8000:0x10000] + flash[0x30000:]).hexdigest()
    path = os.path.join(CACHE, key + '.json')
    if os.path.exists(path):
        A = json.load(open(path))
        if A.get('_v') == 19:
            return {k: (tuple(v) if isinstance(v, list) else v) for k, v in A.items()}
    P = addrport.Porter(ref, flash); A = {}; missing = []
    sw = software_name(flash); pid = _pid(sw) if sw else {}
    for name, a in addrport.CAR.items():
        v = pid.get(name)
        if name in PID_NAMES and isinstance(v, int):
            A[name] = v; continue                  # named in this software's own PID table
        ta, nv, tot = P.port(a)
        if ta is not None and nv < max(1, 0.6 * tot): ta = None     # the code sites disagree
        A[name] = ta
        if ta is None: missing.append(name)
    for name, (a, b) in addrport.CAR_BITS.items():
        v = pid.get(name)
        if name in PID_BITS and isinstance(v, tuple):
            A[name] = v; continue
        r_, nv, tot = P.port_bit(a, b)
        if r_ is not None and nv < max(1, 0.6 * tot): r_ = None
        A[name] = r_
        if r_ is None: missing.append(name)
    A['_software'] = sw
    AL = None
    if pid:
        AL, acc, nf = alignport.graded(ref, flash, _pid(REF_SW), pid)
        A['_align_grade'] = [round(acc, 3), nf]
        if not (acc >= ALIGN_MIN and nf >= 10): AL = None
    import collections
    if not (A.get('PVDK_GAIN') and A.get('PVDK_OFS')):
        pc = pvdk_conv_old(flash, bank_base(flash))
        if pc: A['PVDK_OLD'] = list(pc)
    bb = bank_base(flash)
    if bb is not None:
        A['BANK2'], A['_bank2_len'] = bb
        A['HEATERS'] = heaters(flash, *bb)
        ri = lsu_ri_all(flash, *bb)
        if ri: A['LSU_RI'] = ri[0]
        if len(ri) > 1:
            A['LSU_RI2'] = ri[1]
            l2 = lsu2_inputs(flash, pid)
            if l2: A['LSU2'] = l2
        A['BANK_RANGES'] = {str(k): v for k, v in bank_ranges(flash, *bb).items()}
    if not isinstance(pid.get('B_ECULOCK'), tuple):
        # ported by code matching it was wrong on 10 of the -2004 builds (40LRHJ FD58.6 for
        # FD52.11): all injectors stayed cut (EVZ_AUSTOT = FF), and the bench cleared a stray bit
        lb = eculock_bit(flash)
        if lb: A['B_ECULOCK'] = lb
    if not isinstance(pid.get('NSOL'), int):
        ns = nsol_w(flash, pid)
        if ns: A['NSOL_W'] = ns
    for name, key in (('B_HSVE', 'HEAT_LSU'), ('B_HSVE2', 'HEAT_LSU2'), ('B_HSHE', 'HEAT_POST')):
        if isinstance(pid.get(name), (tuple, list)): A[key] = tuple(pid[name])
    if not (A.get('TMOT_CURVE') and A.get('COOLRANGE')):
        cc = coolant_curves(flash, pid.get('TMOTLIN') if isinstance(pid.get('TMOTLIN'), int) else None)
        if cc: A['COOLANT_CURVES'] = cc
    for name, (base, n, size) in ARRAYS.items():
        if A.get(name) is not None: continue
        v = collections.Counter()
        for k in range(n):
            ta, nv, tot = P.port(base + size * k)
            if ta is not None and nv >= max(1, 0.6 * tot): v[ta - size * k] += 1
            if AL is not None and (base + size * k) in AL.map: v[AL.map[base + size * k] - size * k] += 1
        top = v.most_common(1)
        A[name] = top[0][0] if top and top[0][1] >= max(3, n // 2) else None
        if A[name] is None: missing.append(name)
    # Not found by the code around it: the grown code alignment (alignport), if it grades well on
    # this software's own PID names held back from it.
    if missing and AL is not None:
        if True:
            for name in list(missing):
                if name in addrport.CAR and addrport.CAR[name] in AL.map:
                    A[name] = AL.map[addrport.CAR[name]]; missing.remove(name)
                elif name in addrport.CAR_BITS:
                    r_, nv, tot = alignport.port_bit(AL, *addrport.CAR_BITS[name])
                    if r_ is not None and nv >= max(1, 0.6 * tot):
                        A[name] = r_; missing.remove(name)
    # PVDE (boost substitute value) sits right before the boost-sensor gain in every build seen;
    # its own code site is ambiguous between builds.
    if A.get('PVDK_GAIN'): A['PVDE'] = A['PVDK_GAIN'] - 2
    # Second coolant curve (the range with the extra pull-up): when its code site did not port,
    # the record next to TMOT_CURVE whose 20 raw-ADC axis words rise from > 100 to < 1024.
    # 50GPHJ: 0x52 below; the 50WRHJ builds: 0x72 below (H10 0x23BAC). Without it the bench fed
    # the hot range through the cold curve and the WR builds read TMOTLIN 139.5 C at 90 C.
    if A.get('TMOT_CURVE') and not A.get('TMOT_CURVE2'):
        t2 = tmot_curve2(flash, A['TMOT_CURVE'])
        if t2:
            A['TMOT_CURVE2'] = t2
            if 'TMOT_CURVE2' in missing: missing.remove('TMOT_CURVE2')
    # Not found: None. The car leaves that piece out rather than write somewhere wrong.
    if log and missing: log('addrs: not found in this software (left out): ' + ', '.join(missing))
    A['_v'] = 19
    os.makedirs(CACHE, exist_ok=True)
    json.dump(A, open(path, 'w'), indent=1)
    return A
