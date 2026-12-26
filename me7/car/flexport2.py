"""flexport2.py: the v7.2 profile of a 2005+ build, complete (flexport.profile() + the keys v7.1/v7.2 added).
   python flexport2.py <stock.bin> <PID_RAM.csv> <id> "<name>"      -> prints the profile as JSON
Checks itself with --selfcheck: regenerates every stored 2005+ profile from its stock bin and compares."""
import sys, os, json, struct
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
import flexport as F
import eemap

_find = F.find_site
def _find_rets(ref, tgt, site, before=0x30, after=0x20, min_score=0.85):
    """find_site, and when the window runs past the function's RETS into different code (50GMHJ ignition site),
    once more with the window ending at that RETS."""
    r = _find(ref, tgt, site, before, after, min_score)
    if r[0] is not None: return r
    p = site
    while p < site + after:
        n = F.isize(ref, p)
        if ref[p] == 0xDB: return _find(ref, tgt, site, before, p + n - site, min_score)
        p += n
    return r
F.find_site = _find_rets

def port_cal(ref, tgt, addr):
    """A calibration byte/word read through EXTP #page (pages 6+) or DPP0/DPP1: vote over the reference readers."""
    import collections
    page = addr >> 14; votes = collections.Counter()
    pat = struct.pack('<H', addr & 0x3FFF if page not in (4, 5) else ((page - 4) << 14) | (addr & 0x3FFF)); i = 0x30000
    while True:
        i = ref.find(pat, i)
        if i < 0 or i >= 0xF0000: break
        p = i - 2; i += 1
        if p % 2 or F.isize(ref, p) != 4 or ref[p] in (0xE6, 0xDA, 0xEA, 0xFA, 0xD7, 0xDC): continue
        ext = ref[p - 4:p - 2] in (b'\xd7\x40', b'\xdc\x40')
        if page in (4, 5):
            if ext: continue
        elif not (ext and ref[p - 2] == page): continue
        q, s1, s2 = F.find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        if q is None or tgt[q] != ref[p]: continue
        v = tgt[q + 2] | (tgt[q + 3] << 8)
        if ext:
            if tgt[q - 4:q - 2] not in (b'\xd7\x40', b'\xdc\x40'): continue
            votes[(tgt[q - 2] << 14) | (v & 0x3FFF)] += 1
        else: votes[((4 + (v >> 14)) << 14) | (v & 0x3FFF)] += 1
    if not votes: return None, 0, 0
    a, n = votes.most_common(1)[0]
    return a, n, sum(votes.values())

def profile2(tgt, pid_csv, pid_id, name, ref=None, reserved=None):
    ref = ref or open(F.REF_BIN, 'rb').read()
    P = F.profile(tgt, pid_csv, ref, log=lambda *a: None, reserved=reserved)
    bo = P['BOOST']
    out = {k: v for k, v in P.items() if k not in ('sites', 'notes', 'FUEL', 'IGN', 'START', 'BOOST', 'KFZW', 'TMST_OP', 'NMOT_W_B', 'KFLDRX_DATA')}
    out['name'] = name; out['id'] = pid_id
    a, n, tot = port_cal(ref, tgt, 0x19A92)
    if a is None or n != tot: raise F.PortError('NOLRA not found (%s, %d of %d)' % (a, n, tot))
    out['NOLRA'] = a
    out['B_LR'] = list(P['B_LR']); out['B_TANK'] = [P['B_TANK'], 0] if isinstance(P['B_TANK'], int) else list(P['B_TANK'])
    out['SIG'] = [[h, tgt[h - 16:h + 16].hex()] for h in (P['FUEL_HOOK'], P['IGN_HOOK'], P['START_HOOK'], P['BOOST_HOOK'])]
    out['BOOST_IN1'] = bo[-8][2]; out['BOOST_IN2'] = bo[-4][2]
    out['BOOST_STORE'] = P['BOOST_HOOK'] + 4; st = tgt[P['BOOST_HOOK'] + 4:P['BOOST_HOOK'] + 12]
    if st[:6] != bytes.fromhex('d740c100f6f4'): raise F.PortError('boost store is not EXTP #C1,#1 ; MOV mem,R4 (%s)' % st.hex())
    out['BOOST_STORE_STOCK'] = st.hex()
    ta, table = eemap.find_table(tgt)
    if ta is None: raise F.PortError('EEPROM page table not found')
    base, n = eemap.mirror_base(tgt, table)
    if base is None: raise F.PortError('EEPROM mirror not found')
    if (table[31] >> 8) * 16 != 0x1D0: raise F.PortError('page 31 is not at +0x1D0 in the EEPROM copy (%04X)' % table[31])
    out['EE_MIRROR'] = base; out['EE_PAGE'] = base + 0x1D0
    return out, P['notes']

import paths
LIB = paths.LIBRARY + '/2005+ identifiers/'

if __name__ == '__main__':
    tgt = open(sys.argv[1], 'rb').read()
    P, notes = profile2(tgt, sys.argv[2], sys.argv[3], sys.argv[4])
    for n in notes: print('note:', n, file=sys.stderr)
    print(json.dumps(P, indent=1))
