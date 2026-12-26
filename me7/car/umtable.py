"""Monitoring-ASIC (UMKOM) tables read from a build's own code.

The ECU's 40 ms monitoring check (50GPHJ 0xDD308) turns the question value k it got from the
ASIC into a signature (0x300E80/82, run through the Level-2 routines), and a decision tree maps
(signature, 0x302EA0) to an answer index 0..15, or 16 when nothing matches. Each leaf is

    MOV R4,[sig]; CMP R4,#s; JMPR cc_NZ; MOV R5,[x]; CMP R5,#v; JMPR cc_NZ; MOV R2,#idx; MOV [ans],R2

(MOV [ans],ZEROS for index 0; the first leaf has no MOV R4 in front). Sorted by signature, the leaves give the right answer
for k = 0..15 (checked on 50GPHJ at ME7_SPI 2/3/4/6: signature and 0x302EA0 always match k).

The same routine holds the start-up test (50GPHJ 0xDD2BC): with the engine stopped
(MOVB RL5,[nmot]; JMPR cc_NZ) and a request bit set (MOV R4,[flag]; JNB R4.0), the ASIC must put
0xFF in word 1 (CMPB RL4,#F0 on the question byte, CMP R4,#F on k), else 0x300E6C += 3."""
import re

LEAF = re.compile(rb'\x46\xF4(..)\x3D.\xF2\xF5(..)\x46\xF5(..)\x3D.(?:(?:\xE0(.)|\xE6\xF2(..))\xF6\xF2|\xF6\x8E)(..)', re.S)
START = re.compile(rb'\xF3\xFA(..)\x3D.\xF2\xF4(..)\x9A\xF4.\x00\xF3\xF8(..)\x47\xF8\xF0\x00', re.S)


def phys(a16):
    """Data address as the ME7 sees it (DPP2 = 0x300000 page, DPP3 = system page)."""
    if 0x8000 <= a16 < 0xC000: return 0x300000 + a16 - 0x8000
    if a16 >= 0xC000: return a16
    return None


def parse(flash):
    """dict(answers=[16 ints] in k order, ans_addr, start=(nmot_addr, flag_addr)) or None."""
    w = lambda b: b[0] | (b[1] << 8)
    best = None
    for m in LEAF.finditer(flash):
        sig = w(m.group(1))
        idx = (m.group(4)[0] >> 4) if m.group(4) is not None else (w(m.group(5)) if m.group(5) is not None else 0)
        if m.group(4) is not None and (m.group(4)[0] & 0x0F) != 2: continue
        ans = w(m.group(6))
        # leaves of one tree sit close together and store to the same answer word
        if best is None or best['ans'] != ans or m.start() - best['end'] > 0x400:
            if best is not None and len(best['leaves']) == 16: break
            best = dict(ans=ans, leaves=[], end=m.start())
        best['leaves'].append((sig, idx)); best['end'] = m.end()
    if best is None or len(best['leaves']) != 16: return None
    out = dict(answers=[i for s, i in sorted(best['leaves'])], ans_addr=phys(best['ans']), start=None)
    m = START.search(flash)
    if m:
        out['start'] = (phys(w(m.group(1))), phys(w(m.group(2))))
    return out
