"""flexportq.py: sensorless flex v7.2 profile for a 2003-04 ("Q") 50-series build, ported from the 50QHHJ profile.
   python flexportq.py <stock.bin> <id> "<name>"          -> prints the profile as JSON
   python flexportq.py --selfcheck                         -> ports 50QHHJ to 50QKHJ and compares with the stored profile
Every address is read off the target's own code: the four hook sites and the KFZW lookup are found by matching
the 50QHHJ code with operands masked, operands are read instruction by instruction, RAM used elsewhere is voted
over every reader, and the EEPROM copy is found by booting the target in the emulator (eemap)."""
import sys, os, json, struct, collections
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
import flexport as F
import flexport2 as G
import eemap

import paths
S = paths.STOCK + '/50-series/'
REFQ = S + '50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin'
PROFILES = json.load(open(os.path.join(HERE, 'flex_profiles.json')))

def dec(v, ext):
    """address of a 16-bit operand"""
    if ext is not None: return (ext << 14) | (v & 0x3FFF)
    if v >= 0xC000: return v
    return ((4, 5, 0xC0)[v >> 14] << 14) | (v & 0x3FFF)

def rows(ref, tgt, a, q, before=0x30, after=0x10):
    return F.site_map(ref, tgt, a, q, before, after)

def port_bit(ref, tgt, word, bit):
    """bit number of a flag word in the target: BSET / BCLR sites, matched on the instruction that follows"""
    bo = (word - 0xFD00) // 2; v = collections.Counter()
    for opc in (0x0F | bit << 4, 0x0E | bit << 4):
        pat = bytes((opc, bo)); i = 0x30000
        while True:
            i = ref.find(pat, i)
            if i < 0 or i > 0xF0000: break
            if i % 2 == 0 and F._boundary(ref, i):
                q, s1, s2 = F.find_site(ref, tgt, i + 2, 0x18, 0x10, 0.8)
                if q and tgt[q - 2] & 0x0F == opc & 0x0F: v[(0xFD00 + 2 * tgt[q - 1], tgt[q - 2] >> 4)] += 1
            i += 1
    if not v: return None, 0, 0
    a, n = v.most_common(1)[0]
    return a, n, sum(v.values())

def kfzw_site(ref, R):
    """the CALLS to the 8-bit map lookup that has KFZW1 as its table (the delta KFZW lookup copies its operands)"""
    pat = struct.pack('<H', R['KFZW1'] - 0x10000); i = 0x30000
    while True:
        i = ref.find(pat, i)
        if i < 0: raise F.PortError('KFZW1 loader not found in the reference')
        p = i - 2
        if p % 2 == 0 and ref[p] == 0xE6:
            for k in range(4, 0x20, 2):
                if ref[p + k] == 0xDA and (ref[p + k + 2] | ref[p + k + 3] << 8) == R['R_MAPS8']: return p + k
        i += 1

def profileq(tgt, pid, name, ref=None, R=None, reserved=None, log=lambda *a: None):
    ref = ref or open(REFQ, 'rb').read(); R = R or PROFILES['QHHJ']
    def need(c, msg):
        if not c: raise F.PortError(msg)
    sites = dict(FUEL=R['FUEL_HOOK'], IGN=R['IGN_HOOK'], START=R['START_HOOK'], BOOST=R['BOOST_HOOK'], KFZW=kfzw_site(ref, R))
    tq = {}; allrows = []
    for k, a in sites.items():
        bef = 0x18 if k == 'KFZW' else 0x30                                    # the KFZW lookup opens its function
        q, s1, s2 = F.find_site(ref, tgt, a, bef, 0x20)
        need(q is not None, 'hook site %s not found (best %.2f, next %.2f)' % (k, s1, s2))
        tq[k] = q
        for r in rows(ref, tgt, a, q, bef): allrows.append((k,) + r)
    P = dict(VARIANT='Q', id=pid, name=name)
    def from_rows(key, kinds=('addr', 'raw')):
        V = R[key]; got = set(); n = 0
        for k, rp, tp, op, b1r, b1t, vr, vt, er, et in allrows:
            if op == 0xDA:
                if 'raw' in kinds and vr == V: got.add(vt); n += 1
                continue
            if 'addr' in kinds and op != 0xE6 and dec(vr, er) == V: got.add(dec(vt, et)); n += 1
            elif 'raw' in kinds and vr == V and er is None and op == 0xE6: got.add(vt); n += 1
        return got, n
    P['FUEL_HOOK'] = tq['FUEL']; P['FUEL_STOCK'] = tgt[tq['FUEL']:tq['FUEL'] + 4].hex()
    need(tgt[tq['FUEL']:tq['FUEL'] + 2] == b'\xf2\xf4', 'fuel site is not MOV R4,mem')
    P['KRKTE'] = dec(tgt[tq['FUEL'] + 2] | tgt[tq['FUEL'] + 3] << 8, None); P['FUEL_RET'] = tq['FUEL'] + 4
    P['IGN_HOOK'] = tq['IGN']; P['IGN_STOCK'] = tgt[tq['IGN']:tq['IGN'] + 4].hex()
    need(tgt[tq['IGN']:tq['IGN'] + 2] == b'\xf6\xf2', 'ignition site is not MOV mem,R2')
    P['ZWSUM_W'] = tgt[tq['IGN'] + 2] | tgt[tq['IGN'] + 3] << 8
    P['ZW_SAT'] = tgt[tq['IGN'] - 6:tq['IGN']].hex(); need(P['ZW_SAT'] == R['ZW_SAT'], 'ignition saturation differs (%s)' % P['ZW_SAT'])
    for key, kinds in (('KFZW1', ('raw2',)), ('KFZW_AX', ('raw',)), ('ZW_IN1', ('raw', 'addr')), ('ZW_IN2', ('raw', 'addr')), ('R_MAPS8', ('raw',)),
                       ('R_CURVE', ('raw',)), ('FKSTT_N', ('raw',)), ('FKSTT_X', ('raw',)), ('FKSTT', ('raw',)), ('TMST', ('addr',)),
                       ('R_MAP16', ('raw',)), ('NMOT_W', ('addr', 'raw')), ('BOOST_IN1', ('raw', 'addr')), ('BOOST_IN2', ('raw', 'addr'))):
        if key == 'KFZW1':
            got = set(0x10000 + vt for k, rp, tp, op, b1r, b1t, vr, vt, er, et in allrows if op == 0xE6 and vr == R['KFZW1'] - 0x10000)
        else:
            got, n = from_rows(key, kinds)
            if not got and 'raw' in kinds:                                      # operand kept in its raw 16-bit form in the profile
                got = set(vt for k, rp, tp, op, b1r, b1t, vr, vt, er, et in allrows if vr == R[key])
        need(len(got) == 1, '%s: %s' % (key, sorted(got)))
        P[key] = got.pop()
    P['START_HOOK'] = tq['START']; P['START_STOCK'] = tgt[tq['START']:tq['START'] + 4].hex()
    need(tgt[tq['START']:tq['START'] + 2] == b'\xda\x04', 'start site is not CALLS seg 4')
    P['BOOST_HOOK'] = tq['BOOST']; P['BOOST_STOCK'] = tgt[tq['BOOST']:tq['BOOST'] + 4].hex()
    need(tgt[tq['BOOST']:tq['BOOST'] + 2] == b'\xda\x04', 'boost site is not CALLS seg 4')
    b = tq['BOOST']; need(tgt[b - 16] == 0xE6 and tgt[b - 12] == 0xE6, 'KFLDRX pointer loads not found')
    P['KFLDRX_HDR'] = ((tgt[b - 10] | tgt[b - 9] << 8) << 14) | ((tgt[b - 14] | tgt[b - 13] << 8) & 0x3FFF)
    P['KFLDRX_NX'], P['KFLDRX_NY'] = struct.unpack_from('<HH', tgt, P['KFLDRX_HDR'])
    need((P['KFLDRX_NX'], P['KFLDRX_NY']) == (R['KFLDRX_NX'], R['KFLDRX_NY']), 'KFLDRX size differs')
    P['BOOST_STORE'] = b + 4; st = tgt[b + 4:b + 12]
    need(st[:6] == bytes.fromhex('d740c100f6f4'), 'boost store is not EXTP #C1,#1 ; MOV mem,R4 (%s)' % st.hex())
    P['BOOST_STORE_STOCK'] = st.hex()
    for key in ('TMOTLIN', 'RL_W', 'FRM_W', 'FSTT_W'):
        a, n, tot = F.port_ram(ref, tgt, R[key], 40)
        need(a is not None and n * 2 > tot and n >= 2, '%s not found (%s, %d of %d)' % (key, a, n, tot))
        P[key] = a; log('%s 0x%X (%d of %d readers)' % (key, a, n, tot))
    a, n, tot = port_bit(ref, tgt, R['B_LR'][0], R['B_LR'][1])
    need(a is not None and n == tot, 'B_LR not found (%s %d/%d)' % (a, n, tot)); P['B_LR'] = list(a); P['B_TANK'] = None
    a, n, tot = G.port_cal(ref, tgt, R['NOLRA'])
    need(a is not None and n == tot, 'NOLRA not found (%s, %d of %d)' % (a, n, tot)); P['NOLRA'] = a
    # patch RAM and code space: the same places as on 50QHHJ / 50QKHJ, and they must be unused here
    P['WORK'] = R['WORK']; P['FSTT_REF'] = R['FSTT_REF']
    w0 = 0x8000 | (P['WORK'] - 0x300000)
    refs = F.code_refs(tgt, list(range(w0, w0 + 0x2C, 2)) + list(range(0xBE90, 0xBE9E, 2)))
    need(not refs, 'patch RAM used by code: %s' % [(hex(p), hex(v)) for p, v in refs[:5]])
    z = set(tgt[0xF1000:0xF1A00]); need(len(z) == 1, 'code zone 0xF1000-0xF19FF not free')
    P['CODE_FILL'] = z.pop()
    P['LAYOUT'] = F.layout(tgt, reserved or [])
    P['SIG'] = [[h, tgt[h - 16:h + 16].hex()] for h in (P['FUEL_HOOK'], P['IGN_HOOK'], P['START_HOOK'], P['BOOST_HOOK'])]
    ta, table = eemap.find_table(tgt); need(ta is not None, 'EEPROM page table not found')
    base, n = eemap.mirror_base(tgt, table); need(base is not None, 'EEPROM copy not found')
    need((table[31] >> 8) * 16 == 0x1D0, 'page 31 is not at +0x1D0 in the EEPROM copy')
    P['EE_MIRROR'] = base; P['EE_PAGE'] = base + 0x1D0
    return P

if __name__ == '__main__':
    if sys.argv[1] == '--selfcheck':
        t = open(S + '50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin', 'rb').read()
        P = profileq(t, 'QKHJ', PROFILES['QKHJ']['name'], log=print); St = PROFILES['QKHJ']
        bad = [(k, P.get(k), St[k]) for k in St if k != 'LAYOUT' and json.loads(json.dumps(P.get(k))) != St[k]]
        print('50QHHJ -> 50QKHJ:', 'every address identical to the stored profile' if not bad else bad, '| extra keys', [k for k in P if k not in St])
        print('(LAYOUT is not compared: the stored 50QKHJ one was placed around its speed density pair and launch settings)')
    else:
        P = profileq(open(sys.argv[1], 'rb').read(), sys.argv[2], sys.argv[3], log=lambda *a: print(*a, file=sys.stderr))
        print(json.dumps(P, indent=1))
