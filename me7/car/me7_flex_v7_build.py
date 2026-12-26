"""Sensorless flex fuel v7 for 50WRHJ H10 (70195H10).

v7 = v6 + (1) a shaped blend curve: the timing/boost share is a 17-point table over the blend b
(0, 8, ... 128), interpolated, instead of the v6 straight line from a start blend; (2) boost blending:
KFLDRX gets the ethanol-minus-pump difference added, scaled by the same applied blend b_ign that
scales the timing add. Hook 0xDCA32 (CALLS 04:2124, the KFLDRX lookup) -> CALLS 0F:1600.
Curve table 0x17730 (18 bytes, x1/128). KFLDRX delta block 0xF1700: the KFLDRX header and both axes
copied from the base file, then 96 words of (ethanol - pump) + 0x8000. Config words +1E / +20 (v6
start blend and slope) are unused in v7 and written as 0.

Sensorless flex fuel v6 notes follow (unchanged parts).

v6 = v5 with the estimator reworked after the first car test (WillowT5, 28 Nov 2026), where the
v5 estimator followed the base map's operating-point error instead of the fuel.

Inputs: the base (pump) calibration, and optionally the ethanol calibration of the same car.
  with an ethanol file : ff_hi = KRKTE(eth) / KRKTE(pump), delta KFZW = KFZW1(eth) - KFZW1(pump),
                         cranking factor = FKSTT(eth) / FKSTT(pump)
  fuel only (no file)  : ff_hi from the stoichiometric ratio of eth_pct against base_pct, delta KFZW all
                         zero, cranking factor 1.0. Ignition and cranking then stay exactly the base file's.

Hooks and caves as v5:
  FUEL  0x8AB1E -> JMPS 0F:1000    IGN  0x51E98 -> CALLS 0F:1400    START 0x85C16 -> CALLS 0F:1500

What changed in the fuel cave
  1. Learning window. The factor moves only while ALL of these hold, and have held for "steady" calls:
     closed loop active (B_LR), coolant >= tmot min, rpm in [n lo, n hi], load rl in [rl lo, rl hi].
     Outside the window the factor is frozen (idle, overrun, cold, transients).
  2. Two gains with a different rule. The fast gain is used only in SEARCH state. SEARCH is entered by
     a detected fill, by the fallback / an unsettled stored value at start, and at most once per start
     by rule 4. It ends when the trim has stayed within tol for N learning calls. Otherwise the slow
     gain is used, whatever the trim does.
  3. Settled flag in retained RAM (0x303E9A = 0x00A5). A stored factor is taken as settled at the next
     start only if that flag is set and the factor is strictly inside its window. A factor that was
     pinned on a window edge, or a search that was interrupted by key-off, resumes as SEARCH.
  4. Fuel changed with no fill seen: trim beyond tol_big for "bad" consecutive learning calls, not in
     SEARCH, and not already used this start -> SEARCH, fuel window opened, timing cap = 0.
  5. A fill flagged while the tank reference is 0 (after a battery disconnect or a flash) is no longer
     treated as a fill of the whole tank: window = [min, max], timing cap = the "nothing known" value.

Timing range: the target is 0 up to timing_from and 128 from timing_to (default: the ethanol tune's content);
slope = 128 x 256 / (blend(timing_to) - blend(timing_from)) + 1. The cave clamps the target at 128.

Unchanged from v5: blend b, timing target from E50, ramp, hold-off, litres window and timing cap,
escape, over-range guard, ignition cave, cranking cave.

Config 0x17610 (words): +0 gain fast, +2 ff min, +4 ff max, +6 fallback ff, +8 ff_lo, +A K, +C tol,
  +E N, +10 tol_big, +12 gain slow, +14 ramp mask, +16 hold-off calls, +18 margin (blend units),
  +1A ff_hi - ff_lo, +1C escape calls, +1E timing start (blend), +20 timing slope (x1/256),
  +22 timing cap when nothing is known, +24 fuel factor above which the timing target is 0.
Config 2 0x17720 (words): +0 coolant min (raw, degC = x0.75 - 48), +2 rpm low (x0.25), +4 rpm high,
  +6 load low (x0.0234375 %), +8 load high, +A steady calls, +C bad calls, +E version (6).
Delta KFZW 0x17640 (192 bytes).   Cranking factor 0x17700 (12 words).
Retained RAM: 0x303E90 ff, 92 complement, 94 window low, 96 window high, 98 timing cap, 9A settled.
RAM cleared at every start: 0x301100 ff fraction, 04 magic, 06 call counter, 08 source (1 stored,
  2 fallback), 0A b, 0C b_ign, 0E converge counter, 10 converged, 12 FKSTT stock, 14 FKSTT after the
  factor, 16 refuel taken, 18 hold-off counter, 1A edge counter, 1C timing target, 1E steady counter,
  22 search, 24 bad counter, 26 "no-fill search used", 28 learning now.

Gain: ff moves by gain x (frm_w - 1) / 65536 per learning call (50 calls/s), i.e. time constant
65536 / (50 x gain) seconds of learning time: 100 -> 13 s, 4 -> 5.5 min.

Checksums are not corrected.
"""
import sys, struct
FUEL_HOOK, IGN_HOOK, START_HOOK = 0x8AB1E, 0x51E98, 0x85C16
FUEL_CAVE, IGN_CAVE, START_CAVE = 0xF1000, 0xF1400, 0xF1500
CFG, DKFZW, CRANK, CFG2, CURVE = 0x17610, 0x17640, 0x17700, 0x17720, 0x17730   # page 5: direct addresses 0x7610 ... via DPP1
BOOST_HOOK, BOOST_CAVE, BDELTA = 0xDCA32, 0xF1600, 0xF1700
EE_CAVE = 0xF1800                                          # v7.2: EEPROM copy (save / restore)
EE_RESTORE, EE_SRC, EE_SAVE = EE_CAVE, EE_CAVE + 0xA0, EE_CAVE + 0xC0
EE_MAGIC, EE_TRIED = 0x4653, 0xEE01                        # 'SF' in page word 0; MAGIC work word while the copy is tried
KFLDRX_HDR, KFLDRX_DATA = 0x2BE5E, 0x2BE8E                 # header (16, 6), x axis, y axis, then 6 x 16 words
KRKTE, KFZW1, FKSTT = 0x23776, 0x1322E, 0x163E4
c_ = lambda a: a - 0x10000                               # page-5 flash address -> DPP1 direct address
# ---- build profile: every build-specific number (H10 values; configure() switches to another build)
H10 = dict(name='50WRHJ H10', FUEL_HOOK=0x8AB1E, FUEL_STOCK='d7400800f2f97637', KRKTE=0x23776, FUEL_RET=0x8AB26,
           IGN_HOOK=0x51E98, IGN_STOCK='f7fc0f94', ZWSUM=0x940F, KFZW1=0x1322E, KFZW_AX=0x5036, ZW_IN1=0x9A14, ZW_IN2=0x9A28,
           R_MAPS8=0x1658, START_HOOK=0x85C16, START_STOCK='da04cc18', R_CURVE=0x18CC, FKSTT_N=0x63D6, FKSTT_X=0x63D7,
           FKSTT=0x63E4, TMST=0x3049AF, BOOST_HOOK=0xDCA32, BOOST_STOCK='da042421', R_MAP16=0x2124, KFLDRX_HDR=0x2BE5E,
           KFLDRX_NX=16, KFLDRX_NY=6, TMOTLIN=0x3049AA, NMOT_W=0xF410, RL_W=0xF478, FRM_W=0x30281E, FSTT_W=0x305362,
           FSTT_REF=0x30A25A, B_TANK=(0x3016CD, 0), B_LR=(0xFD34, 4), CFGBASE=0x17610, WORK=0x301100, NOLRA=0x19A92,
           BOOST_STORE=0xDCA36, BOOST_STORE_STOCK='d740c100f6f42619', BOOST_IN1=0xF410, BOOST_IN2=0xA942)
PROFILE = None
def configure(P):
    """Switch every build-specific global to profile P (a dict like H10)."""
    global PROFILE, FUEL_HOOK, IGN_HOOK, START_HOOK, BOOST_HOOK, CFG, DKFZW, CRANK, CFG2, CURVE, KRKTE, KFZW1, FKSTT
    global KFLDRX_HDR, KFLDRX_DATA, ACC, MAGIC, CNT, SRC, BL, BIGN, CCNT, CONV, FK0, FK1, RFDONE, HOLDC, ESC, TGT
    global STEADY, SEARCH, BADC, UNFL, WIN, HOOKS, TMP, IGN_CAVE, BOOST_STORE, OLD_BOOST
    PROFILE = dict(P)
    IGN_CAVE = 0xF1480 if P.get('VARIANT') == 'Q' else 0xF1400            # the 2004 fuel cave is longer (own fill detection)
    FUEL_HOOK, IGN_HOOK, START_HOOK, BOOST_HOOK = P['FUEL_HOOK'], P['IGN_HOOK'], P['START_HOOK'], P['BOOST_HOOK']
    if 'LAYOUT' in P: L_ = P['LAYOUT']; CFG, DKFZW, CRANK, CFG2, CURVE = (L_[k] for k in ('CFG', 'DKFZW', 'CRANK', 'CFG2', 'CURVE'))
    else: b = P['CFGBASE']; CFG, DKFZW, CRANK, CFG2, CURVE = b, b + 0x30, b + 0xF0, b + 0x110, b + 0x120
    KRKTE, KFZW1 = P['KRKTE'], P['KFZW1']
    FKSTT = (0x14000 | (P['FKSTT'] & 0x3FFF)) if P['FKSTT'] & 0x4000 else (0x10000 | P['FKSTT'])
    KFLDRX_HDR = P['KFLDRX_HDR']; KFLDRX_DATA = KFLDRX_HDR + 4 + 2 * (P['KFLDRX_NX'] + P['KFLDRX_NY'])
    w0 = 0x8000 | (P['WORK'] - 0x300000)
    ACC, MAGIC, CNT, SRC, BL, BIGN, CCNT, CONV, FK0, FK1 = (w0 + i for i in (0, 4, 6, 8, 0xA, 0xC, 0xE, 0x10, 0x12, 0x14))
    RFDONE, HOLDC, ESC, TGT = (w0 + i for i in (0x16, 0x18, 0x1A, 0x1C))
    STEADY, SEARCH, BADC, UNFL, WIN = (w0 + i for i in (0x1E, 0x22, 0x24, 0x26, 0x28))
    TMP = w0 + 0x2A
    BOOST_STORE = P['BOOST_STORE']
    HOOKS = ((FUEL_HOOK, P['FUEL_STOCK'], bytes([0xFA, 0x0F, *w(FUEL_CAVE & 0xFFFF)])),
             (IGN_HOOK, P['IGN_STOCK'], bytes([0xDA, 0x0F, *w(IGN_CAVE & 0xFFFF)])),
             (START_HOOK, P['START_STOCK'], bytes([0xDA, 0x0F, *w(START_CAVE & 0xFFFF)])),
             (BOOST_STORE, P['BOOST_STORE_STOCK'], bytes([0xDA, 0x0F, *w(BOOST_CAVE & 0xFFFF), 0xCC, 0x00, 0xCC, 0x00])))
    OLD_BOOST = bytes([0xDA, 0x0F, *w(BOOST_CAVE & 0xFFFF)])      # v7.0 hooked the KFLDRX CALLS itself (still removable)
Q_SAVED, Q_DELAY, Q_FILL = 0xBE9C, 500, 50     # 2004 code: retained level word 0x303E9C, 5 s settle (100 calls/s), 5.0 l fill
def ram_op(a):
    """(page or None, 16-bit operand) for a RAM address: DPP2 below 0x304000, else EXTP #page."""
    if 0x300000 <= a < 0x304000: return None, 0x8000 | (a - 0x300000)
    if 0xF000 <= a < 0x10000: return None, a
    return a >> 14, a & 0x3FFF
def extp(a, page):
    if page is not None: a.raw(0xD7, 0x40, page & 0xFF, page >> 8)
ACC, MAGIC, CNT, SRC, BL, BIGN, CCNT, CONV, FK0, FK1 = (0x9100 + i for i in (0, 4, 6, 8, 0xA, 0xC, 0xE, 0x10, 0x12, 0x14))
FF, FFC, WLO, WHI, CAP = 0xBE90, 0xBE92, 0xBE94, 0xBE96, 0xBE98       # retained RAM 0x303E90...
RFDONE, HOLDC, ESC, TGT = 0x9116, 0x9118, 0x911A, 0x911C
STEADY, SEARCH, BADC, UNFL, WIN = 0x911E, 0x9122, 0x9124, 0x9126, 0x9128
STATE = 0xBE9A                                           # retained: 0x00A5 = settled
VERSION = 9                                              # v7.3 (cfg2 +E): fill-safe timing cap (v7.2 = 8: EEPROM copy)
RF_MIN = 10                                              # v7.3: a refuel flag needs the level up by more than 1.0 l to count
R1, R2, R4, R9, R12, R13, R14, R15 = 0xF1, 0xF2, 0xF4, 0xF9, 0xFC, 0xFD, 0xFE, 0xFF
def w(v): return struct.pack('<H', v & 0xFFFF)

class Asm:
    def __init__(s): s.b = bytearray(); s.lab = {}; s.fix = []; s.abs = []
    def raw(s, *x): s.b += bytes(x)
    def L(s, n): s.lab[n] = len(s.b)
    def jr(s, cc, n): s.fix.append((len(s.b), n, 2)); s.raw(cc, 0)
    def jnb(s, bo, bit, n): s.fix.append((len(s.b), n, 4)); s.raw(0x9A, bo, 0, bit << 4)
    def ld(s, r, m): s.raw(0xF2, r, *w(m))               # MOV Rn, mem
    def st(s, m, r): s.raw(0xF6, r, *w(m))               # MOV mem, Rn
    def li(s, r, i): s.raw(0xE6, r, *w(i))               # MOV Rn, #imm16
    def z(s, m): s.raw(0xF6, 0x8E, *w(m))                # MOV mem, ZEROS
    def cmpm(s, r, m): s.raw(0x42, r, *w(m))
    def cmpi(s, r, i): s.raw(0x46, r, *w(i))
    def ja(s, n): s.abs.append((len(s.b), n)); s.raw(0xEA, 0x00, 0, 0)   # JMPA cc_UC, label
    def done(s, base=0):
        for pos, n in s.abs: s.b[pos + 2:pos + 4] = w((base + s.lab[n]) & 0xFFFF)
        for pos, n, size in s.fix:
            rel = (s.lab[n] - (pos + size)) // 2; assert -128 <= rel <= 127, n
            s.b[pos + (1 if size == 2 else 2)] = rel & 0xFF
        return bytes(s.b)
UC, Z, NZ, ULT, UGE, ULE, UGT, NN, NV = 0x0D, 0x2D, 0x3D, 0x8D, 0x9D, 0xFD, 0xED, 0x7D, 0x5D

def fuel_cave():
    a = Asm(); C = c_(CFG); C2 = c_(CFG2); R3 = 0xF3
    for r in (1, 2, 3, 4): a.raw(0x88, r << 4)                              # push R1-R4
    # ---- first call after a start: take the stored ff if it is valid, else the fallback
    a.ld(R1, MAGIC); a.cmpi(R1, 0x5AA5); a.jr(Z, 'inited')
    a.L('chk'); a.ld(R1, FF); a.ld(R2, FFC); a.raw(0x50, 0x21)             # XOR R2,R1
    a.cmpi(R2, 0xFFFF); a.jr(NZ, 'bad')
    a.cmpm(R1, C + 2); a.jr(ULT, 'bad'); a.cmpm(R1, C + 4); a.jr(UGT, 'bad')
    a.raw(0xE0, 0x12)                                                      # source 1
    a.ld(R3, WLO); a.ld(R4, WHI)                                           # stored window still sane?
    a.cmpm(R3, C + 2); a.jr(ULT, 'wbad'); a.cmpm(R4, C + 4); a.jr(UGT, 'wbad')
    a.raw(0x40, 0x34); a.jr(UGT, 'wbad')
    a.ld(R3, STATE); a.cmpi(R3, 0x00A5); a.jr(NZ, 'uns')                   # settled at key-off, and not on a window edge?
    a.cmpm(R1, WLO); a.jr(ULE, 'uns'); a.cmpm(R1, WHI); a.jr(UGE, 'uns')
    a.st(CONV, R2); a.jr(UC, 'seeded')
    a.L('uns'); a.st(SEARCH, R2); a.z(STATE); a.jr(UC, 'seeded')
    a.L('bad'); a.raw(0xDA, 0x0F, *w(EE_RESTORE & 0xFFFF))                 # v7.2: retained RAM lost (battery)? the EEPROM copy
    a.raw(0x48, 0x11); a.jr(Z, 'chk')                                      # restored: check it like the retained values
    a.ld(R1, C + 6); a.st(FF, R1); a.raw(0xF0, 0x21); a.raw(0x91, 0x20); a.st(FFC, R2)
    a.raw(0xE0, 0x22)                                                      # source 2
    a.L('wbad'); a.ld(R3, C + 2); a.st(WLO, R3); a.ld(R3, C + 4); a.st(WHI, R3)
    a.ld(R3, C + 0x22); a.st(CAP, R3)                                      # nothing known about the tank: configured timing cap
    a.raw(0xE0, 0x13); a.st(SEARCH, R3); a.z(STATE)
    a.L('seeded'); a.raw(0xDA, 0x0F, *w(EE_SRC & 0xFFFF))                  # v7.2: source 3 = taken from the EEPROM copy
    a.st(SRC, R2); a.z(ACC); a.li(R1, 0x5AA5); a.st(MAGIC, R1)
    a.L('inited'); a.raw(0x24, 0x8F, *w(CNT))                              # counter += 1
    a.raw(0xDA, 0x0F, *w(EE_SAVE & 0xFFFF))                                # v7.2: keep the EEPROM copy current
    P = PROFILE
    if P.get('VARIANT') == 'Q':
        # ---- refuel, 2004 code (no B_TANK): the level saved while running (retained) against the level a few seconds
        # after the start. +5.0 l or more = a fill, with the saved level as "before". Decided once per start.
        lpg, lop = ram_op(P['FSTT_W'])
        a.ld(R1, RFDONE); a.raw(0x48, 0x10); a.jr(NZ, 'qtrack')            # decided this start: keep the saved level current
        a.ld(R1, CNT); a.cmpi(R1, Q_DELAY); a.jr(ULT, 'qno')               # let the level settle after the start
        extp(a, lpg); a.ld(R3, lop); a.raw(0x48, 0x30); a.jr(Z, 'qno')     # no level yet
        a.raw(0xE0, 0x11); a.st(RFDONE, R1)
        a.ld(R4, Q_SAVED); a.raw(0x48, 0x40); a.jr(Z, 'qtrack')           # nothing saved (first start, battery): no fill
        a.raw(0xF0, 0x14); a.raw(0x06, 0xF1, *w(Q_FILL)); a.raw(0x40, 0x31); a.jr(ULT, 'qtrack')
        a.ja('rf2')                                                        # a fill: before = saved, now = level
        a.L('qtrack'); extp(a, lpg); a.ld(R3, lop); a.raw(0x48, 0x30); a.jr(Z, 'qno'); a.st(Q_SAVED, R3)
        a.L('qno'); a.ja('norf')
    else:
        # ---- refuel: rising B_TANK (0x3016CD.0), once per start
        tb, tbit = P['B_TANK']; tw = tb & ~1; tbit += 8 * (tb & 1)
        pg, op = ram_op(tw); extp(a, pg); a.ld(R1, op); a.fix.append((len(a.b), 'rf', 4)); a.raw(0x8A, 0xF1, 0, tbit << 4)   # JB R1.bit (B_TANK)
        a.ja('norf')
        a.L('rf'); a.ld(R1, RFDONE); a.raw(0x48, 0x10); a.jr(Z, 'rf2'); a.ja('norf')
    a.L('rf2'); a.raw(0xE0, 0x11); a.st(RFDONE, R1)
    pg, op = ram_op(P['FSTT_W']); extp(a, pg); a.ld(R3, op)               # level now (0.1 l)
    pg, op = ram_op(P['FSTT_REF']); extp(a, pg); a.ld(R4, op)             # level before the fill
    if P.get('VARIANT') != 'Q':                                            # (2004 code: its own +5 l test decided already)
        a.raw(0x48, 0x30); a.jr(Z, 'rfgo'); a.raw(0x48, 0x40); a.jr(Z, 'rfgo')   # a level unknown: handled below (nothing known)
        a.raw(0xF0, 0x24); a.raw(0x06, 0xF2, *w(RF_MIN)); a.raw(0x40, 0x32)      # R2 = before + 1.0 l ; CMP now, R2
        a.jr(UGT, 'rfgo'); a.ja('norf')                                    # v7.3: flag without the level going up: not a fill,
        a.L('rfgo')                                                        #   window and timing cap kept as they are
    a.st(SEARCH, R1)                                                       # a fill: search with the fast gain
    a.z(CONV); a.z(BIGN); a.z(CCNT); a.z(STATE); a.z(BADC)                 # base timing until re-converged
    a.raw(0x48, 0x30); a.jr(Z, 'rfwide'); a.raw(0x48, 0x40); a.jr(Z, 'rfwide')   # v6: reference 0 = nothing known
    if P.get('VARIANT') == 'Q': a.raw(0x40, 0x43); a.jr(UGT, 'rfwide')
    a.ld(R1, BL); a.cmpm(R1, CAP); a.jr(ULE, 'k1'); a.ld(R1, CAP)          # timing cap: start from min(b, old cap)
    a.L('k1'); a.raw(0x1B, 0x14); a.raw(0x7B, 0x33); a.ld(R1, 0xFE0E); a.st(CAP, R1)    # x old / new (kept in CAP for a moment)
    a.ld(R1, BL); a.raw(0x1B, 0x14); a.raw(0x7B, 0x33); a.ld(R1, 0xFE0E)   # b x old / new
    a.raw(0xF0, 0x23); a.raw(0x20, 0x24)                                   # R2 = litres added
    a.li(R4, 0x80); a.raw(0x1B, 0x24); a.raw(0x7B, 0x33); a.ld(R2, 0xFE0E) # 128 x added / new
    a.ld(R4, CAP); a.raw(0x00, 0x42); a.raw(0x02, R4, *w(C + 0x18))        # cap = that + 128 x added / new + margin
    a.cmpi(R4, 0x80); a.jr(ULE, 'k2'); a.li(R4, 0x80)
    a.L('k2'); a.st(CAP, R4)
    a.raw(0x00, 0x21)                                                      # highest blend the mix can have
    a.raw(0x22, R1, *w(C + 0x18)); a.jr(UGE, 'm1'); a.raw(0xE0, 0x01)      # - margin
    a.L('m1'); a.raw(0x02, R2, *w(C + 0x18))                               # + margin
    a.ld(R4, C + 0x1A)
    for r, rr in ((1, R1), (2, R2)):                                       # blend -> ff
        a.raw(0x1B, (r << 4) | 4); a.ld(rr, 0xFE0E); a.raw(0x7C, 0x70 | r); a.ld(R3, 0xFE0C); a.raw(0x5C, 0x93)
        a.raw(0x70, (r << 4) | 3); a.raw(0x02, rr, *w(C + 8))
    a.cmpm(R1, C + 2); a.jr(UGE, 'm2'); a.ld(R1, C + 2)
    a.L('m2'); a.cmpm(R2, C + 4); a.jr(ULE, 'm3'); a.ld(R2, C + 4)
    a.L('m3'); a.st(WLO, R1); a.st(WHI, R2); a.jr(UC, 'norf')
    a.L('rfwide'); a.ld(R1, C + 2); a.st(WLO, R1); a.ld(R1, C + 4); a.st(WHI, R1)
    a.ld(R1, C + 0x22); a.st(CAP, R1)
    a.L('norf')
    # ---- learning window (v6): closed loop, warm, rpm and load in the band, and all of that for "steady" calls
    lw, lb = P['B_LR']; a.fix.append((len(a.b), 'nolearn', 4)); a.raw(0x9A, (lw - 0xFD00) // 2, 0, lb << 4)   # JNB B_LR
    pg, op = ram_op(P['TMOTLIN']); extp(a, pg); a.raw(0xC2, R1, *w(op))   # coolant (TMOTLIN)
    a.cmpm(R1, C2 + 0); a.jr(ULT, 'nolearn')
    a.ld(R1, P['NMOT_W']); a.cmpm(R1, C2 + 2); a.jr(ULT, 'nolearn'); a.cmpm(R1, C2 + 4); a.jr(UGT, 'nolearn')
    a.ld(R1, P['RL_W']); a.cmpm(R1, C2 + 6); a.jr(ULT, 'nolearn'); a.cmpm(R1, C2 + 8); a.jr(UGT, 'nolearn')
    a.ld(R1, STEADY); a.cmpm(R1, C2 + 0xA); a.jr(UGE, 'learn')
    a.raw(0x08, 0x11); a.st(STEADY, R1); a.jr(UC, 'nl2')
    a.L('nolearn'); a.z(STEADY)
    a.L('nl2'); a.z(WIN); a.ja('blend')
    # ---- learning
    a.L('learn'); a.raw(0xE0, 0x11); a.st(WIN, R1)
    pg, op = ram_op(P['FRM_W']); extp(a, pg); a.ld(R1, op); a.raw(0x26, R1, *w(0x8000))   # frm_w - 1.0
    a.raw(0xF0, 0x21); a.jr(NN, 'pos'); a.raw(0x81, 0x20); a.L('pos')      # R2 = |delta|
    a.cmpm(R2, C + 0xC); a.jr(UGT, 'notconv')
    a.z(BADC); a.ld(R2, CCNT); a.cmpm(R2, C + 0xE); a.jr(UGE, 'setconv')
    a.raw(0x08, 0x21); a.st(CCNT, R2); a.jr(UC, 'endc')
    a.L('setconv'); a.raw(0xE0, 0x12); a.st(CONV, R2); a.z(SEARCH); a.li(R2, 0x00A5); a.st(STATE, R2); a.jr(UC, 'endc')
    a.L('notconv'); a.z(CCNT); a.cmpm(R2, C + 0x10); a.jr(UGT, 'big'); a.z(BADC); a.jr(UC, 'endc')
    a.L('big'); a.z(CONV)
    a.raw(0x48, 0x10); a.jr(0xDD, 'big1'); a.z(BIGN)                       # trim far rich: base timing now
    a.L('big1'); a.ld(R2, BADC); a.raw(0x08, 0x21); a.st(BADC, R2); a.cmpm(R2, C2 + 0xC); a.jr(ULT, 'endc')
    a.ld(R2, UNFL); a.ld(R3, SEARCH); a.raw(0x70, 0x23); a.jr(NZ, 'endc')  # once per start, and not while searching
    a.raw(0xE0, 0x12); a.st(UNFL, R2); a.st(SEARCH, R2); a.z(STATE); a.z(BADC)   # fuel moved with no fill seen: search again
    # v7.3: the window and the timing cap from the last fill are kept. The factor cannot leave that window; if the fuel
    # really is outside it, the factor sits on the edge and the escape below opens the window and zeroes the cap.
    a.L('endc'); a.ld(R2, C + 0x12); a.ld(R3, SEARCH); a.raw(0x48, 0x30); a.jr(Z, 'g'); a.ld(R2, C + 0)
    a.L('g'); a.raw(0x0B, 0x12)                                            # MUL R1,R2 (signed)
    a.ld(R1, 0xFE0E); a.ld(R2, 0xFE0C)
    a.raw(0x02, R1, *w(ACC)); a.raw(0x12, R2, *w(FF))                      # 32-bit add
    a.cmpm(R2, WLO); a.jr(UGE, 'c1'); a.ld(R2, WLO); a.raw(0xE0, 0x01); a.jr(UC, 'clamped')
    a.L('c1'); a.cmpm(R2, WHI); a.jr(ULE, 'free'); a.ld(R2, WHI); a.raw(0xE0, 0x01)
    a.L('clamped'); a.ld(R3, ESC); a.raw(0x08, 0x31); a.st(ESC, R3); a.cmpm(R3, C + 0x1C); a.jr(ULT, 'store')
    a.ld(R3, C + 2); a.st(WLO, R3); a.ld(R3, C + 4); a.st(WHI, R3); a.z(CAP); a.jr(UC, 'store')   # pinned too long: open the fuel window, no ethanol timing until the next fill
    a.L('free'); a.z(ESC)
    a.L('store'); a.st(ACC, R1); a.st(FF, R2); a.raw(0x91, 0x20); a.st(FFC, R2)
    # ---- blend and the guarded timing blend
    a.L('blend'); a.ld(R1, FF); a.raw(0x22, R1, *w(C + 8)); a.jr(UGE, 'b1'); a.raw(0xE0, 0x01)
    a.L('b1'); a.ld(R2, C + 0xA); a.raw(0x1B, 0x12); a.ld(R1, 0xFE0C)      # b = (ff - ff_lo) x K >> 16
    a.cmpi(R1, 0x80); a.jr(ULE, 'b2'); a.li(R1, 0x80)
    a.L('b2'); a.st(BL, R1)
    a.cmpm(R1, CAP); a.jr(ULE, 'b3'); a.ld(R1, CAP)                        # timing only: never above the litres-based cap
    a.L('b3'); a.ld(R2, FF); a.cmpm(R2, C + 0x24); a.jr(ULE, 'b4'); a.raw(0xE0, 0x01)  # more fuel than ethanol can explain: no ethanol timing
    a.L('b4')                                                              # v7: target = curve table at b (0..128), interpolated
    a.raw(0xF0, 0x21); a.raw(0x7C, 0x32); a.raw(0xF0, 0x31); a.raw(0x68, 0x37)        # R2 = b >> 3, R3 = b & 7
    a.raw(0xF4, 0x22, *w(c_(CURVE))); a.raw(0xC0, 0x21)                    # R1 = T[i]
    a.raw(0xF4, 0x82, *w(c_(CURVE) + 1)); a.raw(0xC0, 0x84)                # R4 = T[i + 1]
    a.raw(0x20, 0x41); a.raw(0x0B, 0x43); a.ld(R4, 0xFE0E); a.raw(0x7C, 0x34); a.raw(0x00, 0x14)   # R1 += (T[i+1] - T[i]) x frac >> 3
    a.L('t2'); a.st(TGT, R1)
    a.ld(R2, BIGN); a.raw(0x40, 0x12); a.jr(UGT, 'rise')
    a.raw(0xF0, 0x21); a.jr(UC, 'setb')                                    # b <= b_ign: follow down at once
    a.L('rise'); a.ld(R3, CONV); a.raw(0x48, 0x30); a.jr(Z, 'setb')        # not converged: hold
    a.ld(R3, CNT); a.raw(0x62, R3, *w(C + 0x14)); a.jr(NZ, 'setb'); a.raw(0x08, 0x21)   # ramp: +1 per (mask+1) calls
    a.L('setb'); a.ld(R3, HOLDC); a.cmpm(R3, C + 0x16); a.jr(UGE, 'nh')
    a.raw(0x08, 0x31); a.st(HOLDC, R3); a.raw(0xE0, 0x02)                  # first seconds after a start: pump timing
    a.L('nh'); a.st(BIGN, R2)
    # ---- effective KRKTE
    if P.get('VARIANT') == 'Q':                                            # 2004 code: MOV R4,[KRKTE] was replaced; R9 is live
        a.raw(0xD7, 0x40, KRKTE >> 14, 0x00); a.ld(R1, KRKTE & 0x3FFF)
        a.ld(R2, FF); a.raw(0x1B, 0x12)                                    # MULU R1,R2
        a.ld(R1, 0xFE0C); a.ld(R2, 0xFE0E)
        a.raw(0x5C, 0x11); a.raw(0x7C, 0xF2); a.raw(0x70, 0x12)            # R1 = MD >> 15
        a.st(TMP, R1)
        for r in (4, 3, 2, 1): a.raw(0x98, r << 4)
        a.ld(R4, TMP)
    else:
        a.raw(0xD7, 0x40, KRKTE >> 14, 0x00); a.ld(R9, KRKTE & 0x3FFF)
        a.ld(R2, FF); a.raw(0x1B, 0x92)
        a.ld(R9, 0xFE0C); a.ld(R2, 0xFE0E)
        a.raw(0x5C, 0x19); a.raw(0x7C, 0xF2); a.raw(0x70, 0x92)            # R9 = MD >> 15
        for r in (4, 3, 2, 1): a.raw(0x98, r << 4)
    a.raw(0xFA, P['FUEL_RET'] >> 16, *w(P['FUEL_RET'] & 0xFFFF))
    return a.done(FUEL_CAVE)

def ign_cave():
    if PROFILE.get('VARIANT') == 'Q': return ign_cave_q()
    a = Asm()
    for r in (1, 2, 3, 4, 5, 12, 13, 14, 15): a.raw(0x88, r << 4)
    P = PROFILE
    a.li(R12, c_(DKFZW)); a.li(R13, P['KFZW_AX']); a.ld(R14, P['ZW_IN1']); a.ld(R15, P['ZW_IN2'])
    a.raw(0xDA, 0x04, *w(P['R_MAPS8']))                                          # stock signed-byte map interpolator
    a.raw(0xD0, 0x84)                                                      # MOVBS R4,RL4
    a.ld(0xF5, BIGN); a.raw(0x0B, 0x45); a.ld(R4, 0xFE0E); a.raw(0xBC, 0x74)   # x b_ign, ASHR 7
    a.raw(0x01, 0xC8); a.jr(NV, 'ok'); a.raw(0xE7, 0xFC, 0x7F, 0x00); a.raw(0x19, 0xC0)   # ADDB RL6,RL4 + stock saturation
    a.L('ok')
    for r in (15, 14, 13, 12, 5, 4, 3, 2, 1): a.raw(0x98, r << 4)
    a.raw(0xF7, 0xFC, *w(P['ZWSUM'])); a.raw(0xDB, 0x00)                   # displaced store ; RETS
    return a.done()

BOOST_FIRST_CALL = 4          # v7.0 only: cave offset of the chained CALLS (kept so v7.0 bins can still be removed)
OLD_BOOST = None
def boost_cave():
    """v7.1: replaces the store of the KFLDRX result (EXTP #C1,#1 ; MOV [ldrx],R4 -> CALLS cave ; NOP ; NOP).
    The KFLDRX lookup itself (stock, or a map switch shim that picks the map) is never touched, so the delta goes on
    top of whichever map was selected, whatever order the patches went in.
    ldrx = R4 + (delta(n, y) - 0x8000) x b_ign / 128, clamped to 0..FFFF; then the displaced store."""
    a = Asm(); P = PROFILE
    for r in (5, 12, 13, 14, 15): a.raw(0xEC, 0xF0 | r)                   # PUSH (the code after the store gets them back as they were)
    a.ld(0xF5, BIGN); a.raw(0x48, 0x50); a.jr(Z, 'out')                    # no ethanol share: value as looked up
    a.raw(0xEC, 0xF4)                                                      # push base
    a.li(R12, BDELTA & 0x3FFF); a.li(R13, BDELTA >> 14)
    a.ld(R14, P['BOOST_IN1']); a.ld(R15, P['BOOST_IN2'])                   # the lookup's own inputs (same operands as the stock code)
    a.raw(0xDA, 0x04, *w(P['R_MAP16']))                                    # delta + 0x8000 at the same point
    a.raw(0x26, R4, *w(0x8000))                                            # signed delta
    a.ld(0xF5, BIGN); a.raw(0x0B, 0x45)                                    # MUL R4,R5 (signed)
    a.ld(R4, 0xFE0E); a.ld(0xF5, 0xFE0C); a.raw(0x7C, 0x74); a.raw(0x5C, 0x95); a.raw(0x70, 0x45)   # R4 = MD >> 7
    a.raw(0xFC, 0xF5)                                                      # R5 = base
    a.raw(0x48, 0x40); a.jr(0xDD, 'pos')                                   # CMP R4,#0 ; JMPR SGE
    a.raw(0x00, 0x54); a.jr(0x9D, 'neg0'); a.raw(0xF0, 0x45); a.jr(UC, 'out')   # negative: ADD R5,R4 ; no carry = underflow -> 0
    a.L('neg0'); a.raw(0xE0, 0x04); a.jr(UC, 'out')
    a.L('pos'); a.raw(0x00, 0x54); a.jr(0x9D, 'ok'); a.li(0xF5, 0xFFFF)     # positive: ADD R5,R4 ; overflow -> FFFF
    a.L('ok'); a.raw(0xF0, 0x45)
    a.L('out')
    for r in (15, 14, 13, 12, 5): a.raw(0xFC, 0xF0 | r)                   # POP
    a.raw(*bytes.fromhex(P['BOOST_STORE_STOCK'])); a.raw(0xDB, 0x00)      # displaced EXTP + store ; RETS
    return a.done()

def ign_cave_q():
    """2004 code: the hook replaces MOV [ZWSUM_W],R2, where R2 = KFZW1 x (255 - w) + KFZW2 x w (base angle x 255).
    Adds delta KFZW x b_ign / 128, x 255, with the stock saturation, then makes the displaced store."""
    a = Asm(); P = PROFILE
    for r in (1, 3, 4, 5, 12, 13, 14, 15): a.raw(0x88, r << 4)
    a.st(TMP, R2)                                                          # the interpolator uses R2: keep the stock sum
    a.li(R12, c_(DKFZW)); a.li(R13, P['KFZW_AX']); a.ld(R14, P['ZW_IN1']); a.ld(R15, P['ZW_IN2'])
    a.raw(0xDA, 0x04, *w(P['R_MAPS8']))                                    # stock signed-byte map interpolator
    a.raw(0xD0, 0x84)                                                      # MOVBS R4,RL4
    a.ld(0xF5, BIGN); a.raw(0x0B, 0x45); a.ld(R4, 0xFE0E); a.raw(0xBC, 0x74)   # x b_ign, ASHR 7
    a.li(0xF5, 0xFF); a.raw(0x0B, 0x45); a.ld(R4, 0xFE0E)                 # x 255 (the blend scale of R2)
    a.ld(R2, TMP); a.raw(0x00, 0x24)                                       # ADD R2,R4
    a.jr(NV, 'ok'); a.raw(*bytes.fromhex(P['ZW_SAT']))                     # stock saturation (MOV R2,#7FFF ; ADDC R2,#0)
    a.L('ok')
    for r in (15, 14, 13, 12, 5, 4, 3, 1): a.raw(0x98, r << 4)
    a.raw(0xF6, 0xF2, *w(P['ZWSUM_W'])); a.raw(0xDB, 0x00)                 # displaced store ; RETS
    return a.done()


def _ee_sum(a, pg):
    """R2 = 0xFFFF - (sum of page bytes 0-13 + 30), the EEPROM page checksum of page 31 (R1, R3, R4 scratch)."""
    a.li(R2, 30); a.li(R4, pg)
    a.L('sum'); a.raw(0x98, 0x14)                                                    # MOV R1,[R4+]
    a.raw(0xF0, 0x31); a.raw(0x66, 0xF3, *w(0x00FF)); a.raw(0x00, 0x23)             # MOV R3,R1 ; AND R3,#FF ; ADD R2,R3
    a.raw(0x7C, 0x81); a.raw(0x00, 0x21)                                             # SHR R1,#8 ; ADD R2,R1
    a.cmpi(R4, pg + 14); a.jr(ULT, 'sum')
    a.raw(0x91, 0x20)                                                                # CPL R2


def _ee_words():
    """Page 31 words 1-6 and where each lives: ff, window low, window high, timing cap, settled flag, saved level (2004)."""
    return [FF, WLO, WHI, CAP, STATE, Q_SAVED if PROFILE.get('VARIANT') == 'Q' else None]


def ee_cave():
    """v7.2: the learned values kept in EEPROM page 31 as well, so a battery disconnect does not lose them.
    The firmware keeps its EEPROM in a RAM mirror (EE_MIRROR, 480 bytes), loads it at power-up and writes changed
    pages back at key-off, checksum pages only when their checksum is right. Pages 20-31 are unused (zeros + checksum
    on every car read, no code reference on any build), page 31 = mirror + 0x1D0. Page layout (words):
    0 'SF', 1 ff, 2 window low, 3 window high, 4 timing cap, 5 settled flag, 6 saved level (2004) or 0,
    7 checksum = 0xFFFF - (sum of bytes 0-13 + 30). No new SPI code: the stock key-off write saves it.
      EE_RESTORE (fuel cave, retained values bad): copy a good page into the retained words once a start;
                 R1 = 1 when it did (the fuel cave then checks the values as usual), else 0.
      EE_SRC     (fuel cave 'seeded'): R2 1 -> 3 when the values came from the EEPROM copy.
      EE_SAVE    (every fuel call, acts every 64th): page 31 rebuilt from the retained words."""
    pgp, pg = ram_op(PROFILE['EE_PAGE']); assert pgp is None   # page 31 is in the DPP2 page (0x300000-0x303FFF)
    a = Asm()
    # ---- restore (once a start: MAGIC = EE_TRIED marks the try)
    a.ld(R1, MAGIC); a.cmpi(R1, EE_TRIED); a.jr(Z, 'no')
    a.li(R1, EE_TRIED); a.st(MAGIC, R1)
    a.ld(R1, pg); a.cmpi(R1, EE_MAGIC); a.jr(NZ, 'no')
    _ee_sum(a, pg); a.ld(R1, pg + 14); a.raw(0x40, 0x12); a.jr(NZ, 'no')          # checksum right?
    for k, dst in enumerate(_ee_words(), 1):
        if dst is None: continue
        a.ld(R1, pg + 2 * k); a.st(dst, R1)
    a.ld(R1, FF); a.raw(0x91, 0x10); a.st(FFC, R1)                                   # complement for the retained check
    a.raw(0xE0, 0x11); a.raw(0xDB, 0x00)                                             # R1 = 1 ; RETS
    a.L('no'); a.raw(0xE0, 0x01); a.raw(0xDB, 0x00)                                  # R1 = 0 ; RETS
    code = a.done(); assert len(code) <= EE_SRC - EE_RESTORE, len(code)
    code += bytes([PROFILE.get('CODE_FILL', 0x44)]) * (EE_SRC - EE_RESTORE - len(code))
    # ---- source 3
    a = Asm()
    a.ld(R1, MAGIC); a.cmpi(R1, EE_TRIED); a.jr(NZ, 'x'); a.raw(0x48, 0x21); a.jr(NZ, 'x'); a.raw(0xE0, 0x32)
    a.L('x'); a.raw(0xDB, 0x00)
    c2 = a.done(); assert len(c2) <= EE_SAVE - EE_SRC
    code += c2 + bytes([PROFILE.get('CODE_FILL', 0x44)]) * (EE_SAVE - EE_SRC - len(c2))
    # ---- save, every 64th call (about 1.3 s; 0.6 s on the 2004 code)
    a = Asm()
    a.ld(R1, CNT); a.raw(0x66, 0xF1, *w(0x003F)); a.jr(NZ, 'out')
    for r in (2, 3, 4): a.raw(0x88, r << 4)                                         # push R2-R4 (user stack, R0)
    a.li(R1, EE_MAGIC); a.st(pg, R1)
    for k, src in enumerate(_ee_words(), 1):
        if src is None: a.raw(0xE0, 0x01)                                            # R1 = 0
        else: a.ld(R1, src)
        a.st(pg + 2 * k, R1)
    _ee_sum(a, pg); a.st(pg + 14, R2)                                                # checksum last
    for r in (4, 3, 2): a.raw(0x98, r << 4)                                         # pop R4-R2
    a.L('out'); a.raw(0xDB, 0x00)
    return code + a.done()


def start_cave():
    a = Asm()
    P = PROFILE
    a.raw(0xDA, 0x04, *w(P['R_CURVE'])); a.st(FK0, R4)                     # stock FKSTT
    a.raw(0x88, 0x40)
    a.raw(0xC2, R12, *w(P['FKSTT_N'])); a.li(R13, P['FKSTT_X']); a.li(R14, c_(CRANK))
    pg, op = ram_op(P['TMST']); extp(a, pg); a.raw(0xC2, R15, *w(op))     # start temperature
    a.raw(0xDA, 0x04, *w(P['R_CURVE']))                                    # factor x1/1024
    a.raw(0x26, R4, *w(0x0400)); a.jr(UGE, 'p'); a.raw(0xE0, 0x04); a.L('p')
    a.ld(R12, BL); a.raw(0x1B, 0x4C)                                       # x b
    a.ld(R4, 0xFE0E); a.raw(0x7C, 0x74); a.ld(R12, 0xFE0C); a.raw(0x5C, 0x9C); a.raw(0x70, 0x4C)   # >> 7
    a.raw(0x06, R4, *w(0x0400))                                            # M x1/1024
    a.raw(0x98, 0xC0); a.raw(0x1B, 0xC4)                                   # FKSTT x M
    a.ld(R4, 0xFE0E); a.raw(0x7C, 0xA4); a.ld(R12, 0xFE0C)
    a.cmpi(R12, 0x0400); a.jr(ULT, 'ns'); a.li(R4, 0xFFFF); a.jr(UC, 'd')
    a.L('ns'); a.raw(0x5C, 0x6C); a.raw(0x70, 0x4C)
    a.L('d'); a.st(FK1, R4); a.raw(0xDB, 0x00)
    return a.done()

# Stoichiometric fuel volume ratio to E0 at E0, E10 ... E100 (AFR 14.7 / 9.0, densities 0.745 / 0.789), as in the
# Flex Fuel patch's fuel curve.
STOICH = (1.000, 1.036, 1.076, 1.118, 1.164, 1.213, 1.267, 1.326, 1.391, 1.463, 1.542)
def ff_of(pct, base_pct=10):
    """Fuel factor of an ethanol content, relative to the base calibration's content."""
    f = lambda p: STOICH[int(p // 10)] + (STOICH[min(10, int(p // 10) + 1)] - STOICH[int(p // 10)]) * (p % 10) / 10
    return f(pct) / f(base_pct)
def pct_of(ff, base_pct=10):
    """Ethanol content of a fuel factor (inverse of ff_of)."""
    lo, hi = 0.0, 100.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if ff_of(mid, base_pct) < ff: lo = mid
        else: hi = mid
    return (lo + hi) / 2

# Blend curves: (ethanol %, share of the ethanol timing / boost), piecewise linear between knots, 0 before the first.
# Researched shapes (30 Nov 2026): knock resistance rises fastest from E0 to ~E40 and is near its peak ~E60 (Haltech,
# HP Academy); HP Academy's examples: conservative 0 % to E20 then linear to 100 % at E70, aggressive E0 0 / E40 70 % /
# E80 100 %; a tuner's practice: hold the pump maps to ~E20, ramp slowly (curved) to full by ~E70.
CURVES = {
    'late':     ((50, 0.0), (60, 0.15), (70, 0.50), (80, 1.0)),            # held to E50 (Alex's rule), eased in, full at E80
    'linear':   ((20, 0.0), (70, 1.0)),                                      # conservative: E20 -> E70 straight
    'curved':   ((20, 0.0), (35, 0.10), (50, 0.30), (60, 0.55), (70, 1.0)),  # cautious: E20 -> E70, slow start
    'octane':   ((10, 0.0), (40, 0.70), (80, 1.0)),                          # follows the knock-resistance gain
}
def share_at(curve, pct):
    if pct <= curve[0][0]: return curve[0][1]
    for (p0, s0), (p1, s1) in zip(curve, curve[1:]):
        if pct <= p1: return s0 + (s1 - s0) * (pct - p0) / (p1 - p0)
    return curve[-1][1]
def curve_table(curve, ff_hi_nominal, base_pct=10):
    """18 bytes: share x 128 at blend 0, 8, ... 128 (+ a repeat of the last), blend -> ethanol by the fuel ratio."""
    # relative to the two files: 0 at the base file's content, 1 at the ethanol tune's (no change for E10 / E85)
    s0 = share_at(curve, base_pct); span = share_at(curve, pct_of(ff_hi_nominal, base_pct)) - s0
    assert span > 0, 'curve gives no blend between the two files'
    t = []
    for j in range(17):
        ff = 1 + (j * 8 / 128) * (ff_hi_nominal - 1)
        t.append(max(0, min(128, round(128 * (share_at(curve, pct_of(ff, base_pct)) - s0) / span))))
    assert all(b >= a for a, b in zip(t, t[1:])), 'curve must not fall'
    return t + [t[-1]]

def tables(pump, eth):
    kp, ke = (struct.unpack_from('<H', f, KRKTE)[0] for f in (pump, eth))
    sb = lambda x: x - 256 if x > 127 else x
    d = [sb(eth[KFZW1 + i]) - sb(pump[KFZW1 + i]) for i in range(192)]
    assert all(-128 <= x <= 127 for x in d)
    fp, fe = (struct.unpack_from('<12H', f, FKSTT) for f in (pump, eth))
    crank = [max(1024, min(16383, round(1024 * e / p))) for p, e in zip(fp, fe)]
    return ke / kp, d, crank

import json, os
PROFILES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flex_profiles.json')))
for _p in PROFILES.values():
    _p['B_TANK'] = tuple(_p['B_TANK']) if _p.get('B_TANK') else None; _p['B_LR'] = tuple(_p['B_LR'])
def identify(f):
    """The profile whose code matches this bin: all four hook sites with 0x20 bytes either side, stock or patched."""
    hits = []
    for k, P in PROFILES.items():
        ok = True
        for site, hx in P['SIG']:
            ref = bytes.fromhex(hx); h = len(ref) // 2; cur = f[site - h:site + h]
            sk = 12 if site == P['BOOST_HOOK'] else 4                      # KFLDRX: the CALLS (map switch) and the store (flex v7.1)
            if cur[:h] != ref[:h] or cur[h + sk:] != ref[h + sk:]: ok = False; break
        if ok: hits.append(k)
    return hits
configure(H10)

def patch(pump, eth=None, gain=100, fmin=0.90, fmax=1.60, fallback_pct=None, tol=0.03, n=150, tol_big=0.08,
          gain_slow=4, ramp_mask=3, holdoff=1250, margin=13, escape=3000, timing_from=50, base_pct=10, eth_pct=85,
          cap_unknown=0, over_range=0.06, timing_to=None, curve=None, tmot_min=70, n_lo=1500, n_hi=4500, rl_lo=30, rl_hi=110, steady=75, badn=500,
          profile=None):
    f = bytearray(pump)
    # Nothing stored (first start after flashing, or a bad EEPROM copy): the base fuel, x1.000, then search.
    # Alex, 2 Dec 2026 (was E35, 28 Nov): the EEPROM copy (v7.2) now covers battery disconnects.
    fallback = ff_of(base_pct if fallback_pct is None else fallback_pct, base_pct)
    if profile is None:
        ids = identify(f); assert len(ids) == 1, 'software not recognised (matches %s)' % ids; profile = ids[0]
    configure(PROFILES[profile] if isinstance(profile, str) else profile)
    boost_orig = bytes(f[BOOST_HOOK:BOOST_HOOK + 4])                       # stock lookup or a map switch: left as it is
    assert boost_orig[0] == 0xDA and boost_orig != OLD_BOOST, 'KFLDRX lookup 0x%X holds %s' % (BOOST_HOOK, boost_orig.hex())
    for addr, stock, _ in HOOKS:
        assert f[addr:addr + len(stock) // 2] == bytes.fromhex(stock), 'hook site 0x%X is not stock' % addr
    if eth is None: ff_hi, d, crank = ff_of(eth_pct, base_pct), [0] * 192, [1024] * 12
    else:
        assert PROFILE.get('id') in identify(eth) or (PROFILE is H10 and 'H10' in identify(eth)), 'ethanol file is not the same software'
        ff_hi, d, crank = tables(pump, eth)
    assert 1.05 < ff_hi < fmax, 'ethanol / base fuel ratio %.3f out of range' % ff_hi
    k = round(128 * 65536 / ((ff_hi - 1.0) * 32768)) + 1
    if curve is None: curve = CURVES['late']          # timing_from / timing_to are v6 options, unused from v7
    table = curve_table(curve, ff_of(eth_pct, base_pct), base_pct)
    if PROFILE.get('VARIANT') == 'Q':                                      # 2004 code calls the fuel hook 100 times a second, not 50:
        gain, gain_slow = round(gain / 2), max(1, round(gain_slow / 2))   # the same rates per second and the same times
        n, holdoff, escape, steady, badn, ramp_mask = 2 * n, 2 * holdoff, 2 * escape, 2 * steady, 2 * badn, 2 * ramp_mask + 1
    cfg = b''.join(w(x) for x in (gain, int(fmin * 32768), int(fmax * 32768), int(fallback * 32768), 32768, k,
                                   int(tol * 32768), n, int(tol_big * 32768), gain_slow, ramp_mask, holdoff, margin,
                                   round((ff_hi - 1.0) * 32768), escape, 0, 0, cap_unknown,
                                   min(65535, int(ff_hi * (1 + over_range) * 32768))))
    cfg2 = b''.join(w(x) for x in (round((tmot_min + 48) / 0.75), n_lo * 4, n_hi * 4, round(rl_lo / 0.0234375),
                                    round(rl_hi / 0.0234375), steady, badn, VERSION))
    assert len(cfg) == 0x26
    hdr = bytes(f[KFLDRX_HDR:KFLDRX_DATA])
    NKF = PROFILE['KFLDRX_NX'] * PROFILE['KFLDRX_NY']
    if eth is None: bd = [0] * NKF
    else:
        assert eth[KFLDRX_HDR:KFLDRX_DATA] == hdr, 'KFLDRX axes differ between the two files'
        bd = [a - b for a, b in zip(struct.unpack_from('<%dH' % NKF, eth, KFLDRX_DATA), struct.unpack_from('<%dH' % NKF, pump, KFLDRX_DATA))]
    assert all(-32768 < x < 32767 for x in bd)
    blocks = [(FUEL_CAVE, fuel_cave()), (IGN_CAVE, ign_cave()), (START_CAVE, start_cave()), (CFG, cfg),
              (DKFZW, bytes(x & 0xFF for x in d)), (CRANK, b''.join(w(x) for x in crank)), (CFG2, cfg2),
              (CURVE, bytes(table)), (BOOST_CAVE, boost_cave()), (BDELTA, hdr + b''.join(w(x + 0x8000) for x in bd)),
              (EE_CAVE, ee_cave())]
    assert len(blocks[0][1]) <= IGN_CAVE - FUEL_CAVE
    for addr, data in blocks:
        assert f[addr] in (0x44, 0xFF) and all(x == f[addr] for x in f[addr:addr + len(data)]), 'zone at 0x%X is not free' % addr
        f[addr:addr + len(data)] = data
    for addr, _, new in HOOKS: f[addr:addr + len(new)] = new
    info = dict(profile=PROFILE.get('id', 'H10'), mapswitch_chained=boost_orig != bytes.fromhex(PROFILE['BOOST_STOCK']), curve=table, boost_delta=(min(bd), max(bd)), ff_hi=ff_hi, k=k, crank=crank, dmax=max(d), dmin=min(d),
                fuel_only=eth is None, sizes=[len(b) for _, b in blocks], blocks=[(a, len(b)) for a, b in blocks])
    return bytes(f), info

if __name__ == '__main__':
    args = sys.argv[1:]
    pump = open(args[0], 'rb').read(); eth = open(args[1], 'rb').read() if len(args) > 2 else None
    out, info = patch(pump, eth)
    open(args[-1], 'wb').write(out)
    print(info); print('bytes changed', sum(1 for x, y in zip(out, pump) if x != y))


def unpatch(f):
    """Hooks back to what they held before (the KFLDRX site gets back whatever the cave's first call is: stock or the map
    switch's shim), every zone back to its fill. Returns (bytes, profile id)."""
    f = bytearray(f); ids = identify(f); assert len(ids) == 1, 'software not recognised'
    configure(PROFILES[ids[0]])
    assert f[FUEL_HOOK:FUEL_HOOK + 4] == HOOKS[0][2], 'sensorless flex is not installed'
    for addr, stock, new in HOOKS:
        if addr == BOOST_STORE and f[addr:addr + 8] != new: continue      # v7.0 bin: the store was never hooked
        f[addr:addr + len(stock) // 2] = bytes.fromhex(stock)
    if f[BOOST_HOOK:BOOST_HOOK + 4] == OLD_BOOST:                          # v7.0 hooked the lookup: back to what it chained
        f[BOOST_HOOK:BOOST_HOOK + 4] = f[BOOST_CAVE + BOOST_FIRST_CALL:BOOST_CAVE + BOOST_FIRST_CALL + 4]
    # (a v7.0 bin with a map switch added afterwards: the map switch owns the lookup - left as it is)
    fill = PROFILE.get('CODE_FILL', 0x44)
    f[0xF1000:0xF1A00] = bytes([fill]) * 0xA00                             # v7.2: + the EEPROM cave at 0xF1800
    sizes = dict(CFG=0x26, DKFZW=0xC0, CRANK=0x18, CFG2=0x10, CURVE=0x12)
    for k, a in (('CFG', CFG), ('DKFZW', DKFZW), ('CRANK', CRANK), ('CFG2', CFG2), ('CURVE', CURVE)):
        fz = f[a - 1] if f[a - 1] in (0x44, 0xFF) else 0x44
        f[a:a + sizes[k]] = bytes([fz]) * sizes[k]
    return bytes(f), ids[0]


def boost_linked(f):
    """v7.1 never loses the boost add to a map switch. False only for a v7.0 bin whose lookup was taken over afterwards
    (remove and apply again to get v7.1)."""
    configure(PROFILES[identify(f)[0]])
    return f[BOOST_STORE:BOOST_STORE + 8] == HOOKS[3][2] or f[BOOST_HOOK:BOOST_HOOK + 4] == OLD_BOOST
