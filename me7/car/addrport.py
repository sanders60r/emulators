"""Port RAM / internal-RAM addresses from 50GPHJ to another ME7 software by the code that uses
them. The virtual car (carsim.py, engine.py) was built on 50GPHJ's addresses; this finds the
same variables in another software.

For an address A of the reference:
  1. every place in the reference code where A appears as an operand (DPP2 data page:
     0x8000 | (A - 0x300000); EXTP #C1 page: A & 0x3FFF after an EXTP #C1; internal RAM / SFR:
     A itself; bit-addressable words FD00-FDFE: the bitoff byte (A - 0xFD00) / 2),
  2. the code around that place (WB bytes before, WA after, the operand itself masked) is
     looked up in the target: same opcode bytes in front of the operand, best byte-equal score
     over the window,
  3. the target's operand at the same place is decoded back to an address; every reference
     site votes, the address with the most votes wins.

    python car/addrport.py TARGET_SW            # ports the virtual car's address table, grades it
                                                # against the target's PID table where names exist
"""
import os, sys, csv, collections
np = None     # numpy: imported when a software is actually ported (50GPHJ never needs it)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import catalog

WB, WA = 12, 12          # window bytes before / after the operand
MIN_SCORE = 0.70         # share of window bytes that must match


def _forms(a):
    """[(operand bytes, page) ...] for address a; page = EXTP page needed in front (or None)."""
    if 0x300000 <= a < 0x304000:
        v = 0x8000 | (a - 0x300000); return [(bytes([v & 0xFF, v >> 8]), None)]
    if 0x304000 <= a < 0x308000:
        v = a & 0x3FFF; return [(bytes([v & 0xFF, v >> 8]), 0xC1)]
    if 0xFD00 <= a < 0xFE00:                      # word operand, or bitoff byte of a bit instruction
        return [(bytes([a & 0xFF, a >> 8]), None), (bytes([(a - 0xFD00) // 2]), 'bit')]
    if 0xC000 <= a <= 0xFFFF:
        return [(bytes([a & 0xFF, a >> 8]), None)]
    if 0x10000 <= a < 0x14000:                    # calibration through DPP0 = page 4
        v = a - 0x10000; return [(bytes([v & 0xFF, v >> 8]), 'dpp0')]
    if 0x14000 <= a < 0x18000:                    # calibration through DPP1 = page 5
        v = 0x4000 | (a & 0x3FFF); return [(bytes([v & 0xFF, v >> 8]), 'dpp1')]
    if 0x18000 <= a < 0x100000:                   # other pages: offset, with EXTP #page or a page register
        v = a & 0x3FFF; return [(bytes([v & 0xFF, v >> 8]), a >> 14), (bytes([v & 0xFF, v >> 8]), ('reg', a >> 14))]
    return []


def _decode(t, p, form, size):
    """Target operand at p back to an address, in the same form as the reference."""
    if size == 1:
        return 0xFD00 + 2 * t[p]
    v = t[p] | (t[p + 1] << 8)
    if isinstance(form, int):
        return (form << 14) + (v & 0x3FFF)
    if form == 'dpp0':
        return 0x10000 + v if v < 0x4000 else None
    if form == 'dpp1':
        return 0x14000 + (v & 0x3FFF) if 0x4000 <= v < 0x8000 else None
    if isinstance(form, tuple):                   # page register: the target's MOV Rn, #page nearby
        for j in range(max(0, p - 2), min(len(t) - 4, p + 12), 2):
            if t[j] == 0xE6 and 0xF0 <= t[j + 1] <= 0xFF and t[j + 3] == 0 and 1 <= t[j + 2] <= 0x3F:
                return (t[j + 2] << 14) + (v & 0x3FFF)
        return (form[1] << 14) + (v & 0x3FFF)
    if v & 0xC000 == 0x8000:
        return 0x300000 + (v & 0x3FFF)
    if v >= 0xC000:
        return v
    return None


def _sites(r, a):
    """Reference code places where a is an operand: (pos, operand size, form)."""
    out = []
    for ob, form in _forms(a):
        n = len(ob); i = 0
        while True:
            i = r.find(ob, i)
            if i < 0: break
            ok = True
            if isinstance(form, tuple):            # MOV Rn, #page (E6 Fn pp 00) right after the offset load
                ok = any(r[j] == 0xE6 and 0xF0 <= r[j + 1] <= 0xFF and r[j + 2] == form[1] and r[j + 3] == 0
                         for j in range(i + 2, min(len(r) - 4, i + 12), 2))
            elif isinstance(form, int):            # an EXTP #page (D7 40 pp 00 / DC 40 pp 00) shortly before
                pg = bytes([form & 0xFF, form >> 8])
                ok = any(r[j:j + 2] in (b'\xd7\x40', b'\xdc\x40') and r[j + 2:j + 4] == pg for j in range(max(0, i - 8), i - 1))
            if form == 'bit':                      # bitoff byte: in a JB/JNB/BSET/BCLR/BMOV-type opcode
                op = r[i - 1] if i else 0
                ok = (op & 0x0F) in (0x0E, 0x0F) or op in (0x8A, 0x9A, 0xAA, 0xBA, 0x4A, 0x3A, 0x6A, 0x5A, 0x7A, 0x2A)
                ok = ok and i % 2 == 1
            elif i % 2 != 0:
                ok = False
            if ok and form in ('dpp0', 'dpp1') and not (r[i - 2] in (0xF2, 0xF3, 0xA4, 0xB4, 0xE6, 0xC2, 0xE2) or True):
                ok = False
            if ok and 0x8000 <= i < len(r) - 32 and not (0x10000 <= i < 0x30000):   # code, not calibration
                out.append((i, n, form))
            i += 1
    return out


class Porter:
    def __init__(self, ref, tgt):
        global np
        if np is None:
            try:
                import numpy as np
            except ImportError:
                raise ImportError("porting another software needs numpy: run  py -m pip install numpy")
        self.r, self.t = ref, tgt
        self.ta = np.frombuffer(tgt, dtype=np.uint8)

    def port(self, a):
        votes = collections.Counter(); best = {}
        for p, n, form in _sites(self.r, a):
            win = np.frombuffer(self.r[p - WB:p + n + WA], dtype=np.uint8)
            mask = np.ones(len(win), bool); mask[WB:WB + n] = False
            key = self.r[p - 2:p]
            # candidates: same two bytes in front of the operand (opcode + register byte)
            idx = np.nonzero((self.ta[WB - 2:len(self.t) - n - WA - 2] == key[0]) &
                             (self.ta[WB - 1:len(self.t) - n - WA - 1] == key[1]))[0] + WB
            if len(idx) == 0: continue
            if n == 2: idx = idx[idx % 2 == 0]
            if not len(idx): continue
            W = np.stack([self.ta[q - WB:q + n + WA] for q in idx])
            score = (W[:, mask] == win[mask]).mean(1)
            k = int(score.argmax())
            if score[k] < MIN_SCORE or (score == score[k]).sum() > 1: continue
            q = int(idx[k]); ta = _decode(self.t, q, form, n)
            if ta is None: continue
            votes[ta] += 1; best[ta] = max(best.get(ta, 0), float(score[k]))
        if not votes: return None, 0, 0
        ta, nv = votes.most_common(1)[0]
        return ta, nv, sum(votes.values())

    def port_bit(self, a, bit):
        """(address, bit) of a bit variable in a bit-addressable word (0xFD00-0xFDFE): the bit
        instructions that use it in the reference, found in the target the same way; the target's
        word and bit number come from the matched instruction."""
        votes = collections.Counter()
        off = (a - 0xFD00) // 2
        for p in range(0x8000, len(self.r) - 32, 2):
            op = self.r[p]
            if self.r[p + 1] != off: continue
            if (op & 0x0F) in (0x0E, 0x0F):                 # BCLR / BSET: q in the opcode's high nibble
                if op >> 4 != bit: continue
                get = lambda t, q: (0xFD00 + 2 * t[q + 1], t[q] >> 4)
                n = 2
            elif op in (0x8A, 0x9A, 0xAA, 0xBA):            # JB / JNB / JBC / JNBS bitaddr, rel: q in byte 3
                if self.r[p + 3] >> 4 != bit: continue
                get = lambda t, q: (0xFD00 + 2 * t[q + 1], t[q + 3] >> 4)
                n = 4
            else:
                continue
            win = np.frombuffer(self.r[p - WB:p + n + WA], dtype=np.uint8)
            mask = np.ones(len(win), bool); mask[WB + 1] = False
            if n == 4: mask[WB + 3] = False
            idx = np.nonzero(self.ta[WB:len(self.t) - n - WA] == (op & 0x0F if n == 2 else op))[0] + WB
            if n == 2: idx = idx[(self.ta[idx] & 0x0F) == (op & 0x0F)]
            else: idx = idx[self.ta[idx] == op]
            idx = idx[idx % 2 == 0]
            if not len(idx): continue
            W = np.stack([self.ta[q - WB:q + n + WA] for q in idx])
            if n == 2: mask[WB] = False                      # the opcode nibble carries the bit
            score = (W[:, mask] == win[mask]).mean(1)
            k = int(score.argmax())
            if score[k] < MIN_SCORE or (score == score[k]).sum() > 1: continue
            ta_, tb = get(self.t, int(idx[k]))
            if 0xFD00 <= ta_ < 0xFE00: votes[(ta_, tb)] += 1
        if not votes: return None, 0, 0
        (ta_, tb), nv = votes.most_common(1)[0]
        return (ta_, tb), nv, sum(votes.values())


# The virtual car's 50GPHJ addresses (name: address); names are VIDA / A2L names where known.
CAR = dict(
    TMOT=0x30163A, B_LRNWS=0x303353, B_PHADA=0x30318D, PHADA2=0x30318E, VEHCFG=0x304000,
    COOLRANGE=0x301636, TANWE_DUTY=0x301A84, TANWA_DUTY=0x301AA4, ASIC_Q=0x300E6B,
    KR_CYL=0x301518, VKR_1=0x301530, LAMSBG_W=0x30294A, FR_W=0x30281A, LAMSONI_W=0x302736,
    TE_W=0x302986, LDTVM=0x301861, RL_W=0xF47A, MSHFM_W=0xF388, NMOT_W=0xF410, NMOT10=0xF40E,
    RLSOL_W=0x302496, PLSOL_W=0x302C3C, PVDKDS_W=0xF464, ZWOUT=0xF33A, WPED_W=0x301902,
    WDKBA_W=0xF45E, RLMAX_W=0x305772, MSDK_W=0x302BD4, MIFA_W=0x30243C, KUSVKFT_W=0x3035D2,
    TANWRHFE=0x3012D0, TANWRHFA=0x3012E6, DVE_DUTY=0xF440, DVE_SOLL=0xF446, B_ECULOCK_W=0xFD54,
    DVE_DONE_W=0xFD6C, DVE_DIR_W=0xFD68, B_NWS_W=0xFD16, UDSVD_W=0x30192C,
    # calibration (flash)
    PVDE=0x171A0, PVDK_GAIN=0x171A2, PVDK_OFS=0x171A4, TMOT_CURVE=0x23CD4, TMOT_CURVE2=0x23C82)
# bit variables (word, bit) the car uses
CAR_BITS = dict(B_ECULOCK=(0xFD54, 6), DVE_DONE=(0xFD6C, 5), DVE_DIR=(0xFD68, 3), B_NWS=(0xFD16, 14))


def pid_table(sw):
    d = {}
    p = catalog.X(sw) + '_PID_RAM.csv'
    if not os.path.exists(p): return d
    ac = 3                                      # address column (the 50WRHJ-H10 table has a Jump column first)
    for r in csv.reader(open(p, encoding='utf8', errors='ignore')):
        if r and r[0] == 'PID' and 'Address' in r: ac = r.index('Address'); continue
        if len(r) > ac and r[ac].startswith('0x'): d.setdefault(r[1], int(r[ac], 16))
    return d


def port_table(sw, ref_sw='50GPHJ', log=print):
    ref = open(catalog.B(ref_sw), 'rb').read(); tgt = open(catalog.B(sw), 'rb').read()
    P = Porter(ref, tgt); truth = pid_table(sw); out = {}
    good = bad = 0
    for name, a in CAR.items():
        ta, nv, tot = P.port(a)
        tv = truth.get(name)
        mark = '' if tv is None else ('ok' if tv == ta else 'WRONG (PID %06X)' % tv)
        if tv is not None and ta is not None: good += tv == ta; bad += tv != ta
        log('%-12s %06X -> %s  votes %d/%d  %s' % (name, a, '%06X' % ta if ta is not None else '  ??  ', nv, tot, mark))
        out[name] = ta
    for name, (a, b) in CAR_BITS.items():
        r_, nv, tot = P.port_bit(a, b)
        log('%-12s %04X.%-2d -> %s  votes %d/%d' % (name, a, b, '%04X.%d' % r_ if r_ else '  ??  ', nv, tot))
        out[name] = r_
    log('graded against the PID table: %d right, %d wrong' % (good, bad))
    return out


if __name__ == '__main__':
    for sw in sys.argv[1:]:
        print('==', sw); port_table(sw)



def anchor_pairs(ref_sw, sw, exclude=()):
    """(reference address, target address) of the variables named in both PID tables."""
    a, b = pid_table(ref_sw), pid_table(sw)
    return [(a[k], b[k]) for k in a if k in b and k not in exclude]
