"""sdportq.py: speed density v1.1 for the 2003-04 ("Q") 50-series code builds, ported from the 50QKHJ patch set.
   python sdportq.py <stock.bin>          -> prints the profile as JSON
Same method as sdport.py: every site is found by matching the 50QKHJ code around it with operands masked and every
operand is read off the target's own instruction."""
import sys, os, json, struct, collections, csv
HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, '..'), os.path.join(HERE, '..', 'car')): sys.path.insert(0, p)
import flexport as F
import flexport2 as G
import sdport as SD
from sdport import need, w, PortError

import paths
S = paths.STOCK + '/50-series/'
REF = S + '50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin'
import sdcave as NC  # v6.3 (2005+) / v1.2 (2003-04) caves, project review 17 Dec 2026
CAVE = bytes.fromhex(NC.Q_NEW); CAVE_OLD = bytes.fromhex(NC.Q_OLD); OPS = NC.Q_OPS
R = dict(kfk_load=0x6FC12, kfk8_load=0x6FD56, feed=0x6FC34, frz=0xB4592, hook=0xB4630, pvdk=0x171DA, pvdkds=0x302AFC, ml=0xF910,
         nmot=0xF8AC, mlofs=0x15F14, dsu=0x2821C, limp=0x1C064, dhfm0=0x701B0, dhfm1=0x70208, dhfm=[(0x701D2, 'F'), (0x701D4, 'E'), (0x701FE, 'F')])
CAVE_AT = 0xC4700; DUAL = 0x17DF0

def names(path):
    d = {}
    for r in csv.reader(open(path, encoding='utf8', errors='ignore')):
        if len(r) > 3 and r[0].startswith('0x') and r[3].startswith('0x') and r[1]:
            try: d.setdefault(r[1].upper(), int(r[3], 16))
            except ValueError: pass
    return d

def ram_votes(ref, tgt, addr, n=40):
    v = collections.Counter()
    for p in F._operand_sites(ref, addr)[:n]:
        q, s1, s2 = F.find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        if q is None or tgt[q] != ref[p]: continue
        x = w(tgt, q + 2)
        if ref[p - 4:p - 2] in (b'\xd7\x40', b'\xdc\x40'):
            if tgt[q - 4:q - 2] in (b'\xd7\x40', b'\xdc\x40'): v[(tgt[q - 2] << 14) | (x & 0x3FFF)] += 1
        elif 0x8000 <= x < 0xC000: v[0x300000 + (x & 0x3FFF)] += 1
        elif x >= 0xF000: v[x] += 1
    return v

def profile(tgt, ref=None, pid_csv=None, log=lambda *a: None):
    ref = ref or open(REF, 'rb').read(); P = {}
    k = SD.site(ref, tgt, R['kfk_load'], 'KFKHFM lookup', 0x18, 0x18)
    need(tgt[k] == 0xE6, 'KFKHFM lookup has another shape'); hdr = 0x10000 + w(tgt, k + 2)
    need(tgt[hdr:hdr + 2] == b'\x0e\x0e', 'KFKHFM is not 14 x 14 at 0x%X' % hdr); P['kfk'] = hdr + 30
    k = SD.site(ref, tgt, R['kfk8_load'], 'HFM mass correction lookup', 0x18, 0x18)
    need(tgt[k] == 0xE6, 'HFM mass correction lookup has another shape'); hdr = 0x10000 + w(tgt, k + 2)
    need(tgt[hdr:hdr + 2] == b'\x08\x08', 'HFM mass correction is not 8 x 8 at 0x%X' % hdr); P['kfk8'] = hdr + 18
    f = SD.site(ref, tgt, R['feed'], 'MLHFM table read', 4, 0x28)      # 50QHHJ has one more RETS in front of it
    need(tgt[f - 4:f - 2] == b'\xf2\xf4' and tgt[f:f + 6] == b'\x7c\x14\x5c\x14\xd4\x54' and tgt[f + 8:f + 10] == b'\xf6\xf5', 'MLHFM table read has another shape')
    P['feed'] = f; P['feed_stock'] = tgt[f:f + 8].hex(); P['uhfm'] = w(tgt, f - 2)
    need(0x8000 <= P['uhfm'] < 0xC000, 'uhfm_w is not a DPP2 word')
    nm = names(pid_csv) if pid_csv else {}
    for key, pidname in (('pvdkds', 'PVDKDS_W'), ('ml', 'ML_W'), ('nmot', 'NMOT_W')):
        votes = ram_votes(ref, tgt, R[key]); pa = nm.get(pidname)
        top = votes.most_common(1)[0][0] if votes else None
        if pa is not None:
            need(votes.get(pa, 0) >= 3, '%s_w: PID table says 0x%X but the code does not use it there (%s)' % (key, pa, {hex(a): n for a, n in votes.items()}))
            P[key] = pa
        else:
            need(top is not None and votes[top] * 3 >= sum(votes.values()) * 2, '%s_w not found (%s)' % (key, {hex(a): n for a, n in votes.items()}))
            P[key] = top
        log('%s_w 0x%X (PID table %s, code votes %s)' % (key, P[key], hex(pa) if pa else '-', {hex(a): n for a, n in votes.items()}))
    pu = nm.get('UHFM_W'); need(pu is None or pu == 0x300000 + (P['uhfm'] & 0x3FFF), 'uhfm_w: PID table 0x%X, code 0x%X' % (pu or 0, P['uhfm']))
    a, n, tot = G.port_cal(ref, tgt, R['mlofs'])
    need(a is not None and n == tot, 'MLOFS not found (%s, %d of %d)' % (a, n, tot)); P['mlofs'] = a
    need(0x14000 <= a < 0x18000, 'MLOFS is not in the DPP1 page')
    z = SD.site(ref, tgt, R['frz'], 'model delta')
    need(tgt[z:z + 2] == b'\xf2\xf9' and tgt[z + 4:z + 6] == b'\x22\xf9' and tgt[z + 8:z + 0x18] == ref[R['frz'] + 8:R['frz'] + 0x18], 'model delta has another shape')
    P['frz'] = z; P['frz_stock'] = tgt[z:z + 8].hex()
    h = SD.site(ref, tgt, R['hook'], 'model state publish')
    need(tgt[h:h + 2] == b'\xf2\xf4' and tgt[h + 4:h + 6] == b'\xf6\xf4' and tgt[h + 8:h + 12] == b'\xd7\x40\xc1\x00', 'state publish has another shape')
    P['hook'] = h; P['hook_stock'] = tgt[h:h + 8].hex(); P['state'] = w(tgt, h + 2); P['state2'] = w(tgt, h + 6)
    need(P['state2'] == P['state'] + 2 and 0x8000 <= P['state'] < 0xC000, 'model state words are not a DPP2 pair')
    a, n, tot = G.port_cal(ref, tgt, R['pvdk'])
    need(a is not None and n == tot, 'pvdk gradient not found (%s, %d of %d)' % (a, n, tot)); P['pvdk'] = a
    a2, n, tot = G.port_cal(ref, tgt, R['pvdk'] + 2); need(a2 == a + 2, 'pvdk offset is not the word after the gradient')
    need(0x14000 <= a < 0x18000, 'pvdk pair is not in the DPP1 page')
    for key in ('dsu', 'limp'):
        a, n, tot = G.port_cal(ref, tgt, R[key])
        if a is None: a, n, tot = SD.cal_ties(ref, tgt, R[key])
        need(a is not None and n == tot, '%s not found (%s, %d of %d)' % (key, a, n, tot)); P[key] = a
    need(w(tgt, P['dsu']) in (16218, 8109), 'DSUGRAD is neither 16218 nor 8109 (%d)' % w(tgt, P['dsu']))
    # HFM fault decision block: same shape, walked next to the reference
    q0 = SD.site(ref, tgt, R['dhfm0'], 'HFM fault block', 0x18, 0x18); d = q0 - R['dhfm0']; p = R['dhfm0']
    while p < R['dhfm1']:
        n = F.isize(ref, p); ro, to = ref[p], tgt[p + d]
        same = (ro & 0x0F == to & 0x0F) if ro & 0x0F in (0x0E, 0x0F) else ro == to
        need(same and F.isize(tgt, p + d) == n, 'HFM fault block differs from the reference at 0x%X' % (p + d)); p += n
    P['dhfm'] = []
    for a, kind in R['dhfm']:
        q = a + d; need(tgt[q] & 0x0F == (0xF if kind == 'F' else 0xE), 'fault bit at 0x%X is not the expected instruction' % q)
        P['dhfm'].append([q, '%02X' % tgt[q], '%02X' % (tgt[q] ^ 1), tgt[q + 1]])
    need(SD.free_run(tgt, CAVE_AT - 0x10, len(CAVE) + 0x20, 0x44), 'cave 0x%X is not free' % CAVE_AT); P['cave'] = CAVE_AT
    need(SD.free_run(tgt, DUAL - 4, 0x10, 0x44), 'dual pair 0x%X is not free' % DUAL); P['dual'] = DUAL
    return P

def key2(a): return 0x8000 | (a & 0x3FFF)
def cave_bytes(P, dual=False, margin=1600):
    c = bytearray(CAVE)
    def put(o, v): struct.pack_into('<H', c, o, v)
    pair = P['dual'] if dual else P['pvdk']
    O = OPS
    put(O['state'], P['state']); put(O['uhfm'], P['uhfm']); put(O['opG'], 0x4000 | (pair & 0x3FFF)); put(O['opO'], 0x4000 | ((pair + 2) & 0x3FFF))
    put(O['pvdkds'], key2(P['pvdkds'])); put(O['margin'], margin); put(O['state1'], P['state']); put(O['state2'], P['state2'])
    ret = P['hook'] + 8; c[O['seg']] = ret >> 16; put(O['ret'], ret & 0xFFFF)
    return bytes(c)

def build(src, P, dual=False, dhfm=True, frz=True, limp=False, margin=1600):
    out = bytearray(src)
    def wr(a, data, stock=None):
        data = bytes(data)
        if stock is not None: need(bytes(src[a:a + len(data)]) in (bytes(stock), data), 'site 0x%X is neither stock nor this patch' % a)
        out[a:a + len(data)] = data
    wr(P['kfk'], b'\x80' * 196); wr(P['kfk8'], b'\x80' * 64)
    wr(P['feed'], b'\xf2\xf5' + struct.pack('<H', P['ml']) + b'\x02\xf5' + struct.pack('<H', 0x4000 | (P['mlofs'] & 0x3FFF)), bytes.fromhex(P['feed_stock']))
    if frz: wr(P['frz'], bytes.fromhex('E0090D0ACC00CC00'), bytes.fromhex(P['frz_stock']))
    c = cave_bytes(P, dual, margin); cur = bytes(src[P['cave']:P['cave'] + len(c)])
    need(set(cur) == {0x44} or cur[:0x08] == c[:0x08], 'cave 0x%X is not free' % P['cave'])
    out[P['cave']:P['cave'] + len(c)] = c
    wr(P['hook'], bytes([0xFA, P['cave'] >> 16]) + struct.pack('<H', P['cave'] & 0xFFFF) + b'\xcc' * 4, bytes.fromhex(P['hook_stock']))
    if dual and set(src[P['dual']:P['dual'] + 4]) == {0x44}: out[P['dual']:P['dual'] + 4] = src[P['pvdk']:P['pvdk'] + 4]
    if dhfm:
        for q, stk, new_, bo in P['dhfm']: wr(q, bytes.fromhex(new_), bytes.fromhex(stk))
    if limp: out[P['limp']] = 255
    return bytes(out)

if __name__ == '__main__':
    print(json.dumps(profile(open(sys.argv[1], 'rb').read(), log=lambda *a: print(*a, file=sys.stderr)), indent=1))
