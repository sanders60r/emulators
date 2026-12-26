"""sdport.py: speed density v6.2.1 for every 2005+ 50-series code build, ported from the 50GPHJ patch set.
   python sdport.py <stock.bin>           -> prints the profile (every site and operand) as JSON
Each site is found in the target by matching the 50GPHJ code around it with operands masked (flexport.find_site),
and every operand is then read off the target's own instruction. Nothing is carried over by offset."""
import sys, os, json, struct, collections, glob
HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, '..'), os.path.join(HERE, '..', 'car')): sys.path.insert(0, p)
import flexport as F
import flexport2 as G

import paths
S = paths.STOCK + '/50-series/'
REF = glob.glob(S + '50GPHJ/23GPP*/*.bin')[0]
import sdcave as NC  # v6.3 (2005+) / v1.2 (2003-04) caves, project review 17 Dec 2026
CAVE = bytes.fromhex(NC.G_NEW); CAVE_OLD = bytes.fromhex(NC.G_OLD); OPS = NC.G_OPS
R = dict(kfk=0x138C1, kfk_load=0x7638E, feed=0x7634A, hook=0xD332E, pvdk=0x171A2, pvdkds=0xF464, ml=0xF474, uhfm=0xF2DE, nmot=0xF410,
         tmax=0x1629A, tmin=0x2188A, dsu=0x27286,
         dhfm=[(0x76AE2, 'F'), (0x76B2C, 'F'), (0x76B50, 'F'), (0x76BC6, 'F'), (0x76BF0, 'F'), (0x76C0C, 'E'), (0x76C0E, 'E'),
               (0x76CC8, 'F'), (0x76CCA, 'E'), (0x76CCC, 'E')])

class PortError(Exception): pass
def need(c, msg):
    if not c: raise PortError(msg)
def w(b, a): return b[a] | b[a + 1] << 8

def port_imm(ref, tgt, value):
    """a 16-bit immediate (MOV Rn,#value) in the reference -> the target's immediate at the matching instruction"""
    pat = struct.pack('<H', value); i = 0x30000; v = collections.Counter()
    while True:
        i = ref.find(pat, i)
        if i < 0 or i > 0xF0000: break
        p = i - 2; i += 1
        if p % 2 or ref[p] != 0xE6 or not F._boundary(ref, p): continue
        q, s1, s2 = F.find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        if q is not None and tgt[q] == 0xE6 and tgt[q + 1] == ref[p + 1]: v[w(tgt, q + 2)] += 1
    if not v: return None, 0, 0
    a, n = v.most_common(1)[0]
    return a, n, sum(v.values())

def ram_votes(ref, tgt, addr, max_sites=40):
    """what the target has at each reference instruction that uses addr (IRAM word)"""
    v = collections.Counter()
    for p in F._operand_sites(ref, addr)[:max_sites]:
        q, s1, s2 = F.find_site(ref, tgt, p, 0x18, 0x10, 0.8)
        if q is not None and tgt[q] == ref[p]: v[w(tgt, q + 2)] += 1
    return v

def cal_ties(ref, tgt, addr):
    """port_cal for a word whose readers sit in code that exists twice in the target (equal best scores):
    every equally good match must give the same address"""
    page = addr >> 14; pat = struct.pack('<H', addr & 0x3FFF); i = 0x30000; got = collections.Counter()
    while True:
        i = ref.find(pat, i)
        if i < 0 or i >= 0xF0000: break
        p = i - 2; i += 1
        if p % 2 or F.isize(ref, p) != 4 or ref[p - 4:p - 2] not in (b'\xd7\x40', b'\xdc\x40') or ref[p - 2] != page: continue
        start = p - 0x18
        while True:
            x = start; ok = False
            for _ in range(64):
                if x == p: ok = True; break
                if x > p: break
                x += F.isize(ref, x)
            if ok: break
            start += 2
        end = p + 0x10; mask = F.operand_mask(ref, start, end); win = ref[start:end]; fixed = [k for k in range(len(win)) if not mask[k]]
        best = []; j = 0x30000
        while True:
            j = tgt.find(ref[p:p + 2], j)
            if j < 0 or j >= 0xF0000: break
            if j % 2 == 0:
                tw = tgt[j - (p - start):j - (p - start) + len(win)]
                if len(tw) == len(win): best.append((sum(1 for k in fixed if tw[k] == win[k]) / len(fixed), j))
            j += 1
        if not best: continue
        top = max(b[0] for b in best)
        if top < 0.9: continue
        for sc, q in best:
            if sc == top and tgt[q - 4:q - 2] in (b'\xd7\x40', b'\xdc\x40'): got[(tgt[q - 2] << 14) | (w(tgt, q + 2) & 0x3FFF)] += 1
    if not got: return None, 0, 0
    a, n = got.most_common(1)[0]
    return a, n, sum(got.values())

def site(ref, tgt, a, what, before=0x30, after=0x20, ms=0.85):
    q, s1, s2 = F.find_site(ref, tgt, a, before, after, ms)
    need(q is not None, '%s: site not found (best %.2f, next %.2f)' % (what, s1, s2))
    return q

def bit_site(ref, tgt, a, kind):
    """a BSET/BCLR in the reference -> the same instruction in the target (bit number and flag word may differ):
    matched through the instruction after it and the one before it"""
    need(ref[a] & 0x0F == (0xF if kind == 'F' else 0xE), 'reference 0x%X is not the expected bit instruction' % a)
    cands = set()
    nxt = a + 2
    q, s1, s2 = F.find_site(ref, tgt, nxt, 0x18, 0x10, 0.8)
    if q is not None: cands.add(q - 2)
    p = a - 0x20                                   # the instruction before (walk to it)
    while True:
        x = p; ok = False; prev = None
        for _ in range(64):
            if x == a: ok = True; break
            if x > a: break
            prev = x; x += F.isize(ref, x)
        if ok: break
        p += 2
    if prev is not None:
        q, s1, s2 = F.find_site(ref, tgt, prev, 0x18, 0x10, 0.8)
        if q is not None: cands.add(q + (a - prev))
    cands = [c for c in cands if tgt[c] & 0x0F == ref[a] & 0x0F]
    need(len(set(cands)) == 1, 'fault-bit site for 0x%X not found (%s)' % (a, [hex(c) for c in cands]))
    return cands[0]

def ident(f):
    """code build from the ident string (70195G8 ...)"""
    import re
    m = re.search(rb'/(70195[A-Z0-9]+)/(70195[A-Z0-9]+)/', f[0x10000:0x20000])
    return m.group(1).decode() if m else None

def free_run(tgt, a, n, fill): return all(x == fill for x in tgt[a:a + n])

NEWCAVE = 0xF4000                 # every build ported in Dec 2026: free on all of them and clear of launch (0xF0500-0xF08D3),
                                  # flex (0xF1000-0xF19FF), live (0xF2000-0xF2243), XP (0xF3000-0xF31B4), MapSwitch (0xF8000-0xF8367)
                                  # and fast-log (0xFE000-0xFE3AF)
OLDCAVE = {'70195G8': 0xE4560,    # the released 50GPHJ v6.2.1
           '70195H10': 0xE7800}   # the 50WRHJ H10 port of Nov 2026 (cars are running it)

def profile(tgt, ref=None, cave=None, pid_csv=None, log=lambda *a: None):
    ref = ref or open(REF, 'rb').read()
    P = {}
    # KFKHFM: the 14x14 map's address is an immediate at its lookup
    k = site(ref, tgt, R['kfk_load'], 'KFKHFM lookup', 0x18, 0x18)
    need(tgt[k] == 0xE6, 'KFKHFM lookup has another shape'); hdr = 0x10000 + w(tgt, k + 2)
    need(tgt[hdr:hdr + 2] == b'\x0e\x0e', 'KFKHFM is not 14 x 14 at 0x%X' % hdr); P['kfk'] = hdr + 30
    # feed: MLHFM lookup -> ml_w
    f = site(ref, tgt, R['feed'], 'MLHFM lookup')
    need(tgt[f:f + 2] == b'\xf2\xfc' and tgt[f + 4:f + 6] == b'\x0d\x14' and tgt[f + 6:f + 8] == b'\xf0\xec' and tgt[f + 0x2E:f + 0x30] == b'\xf6\xfc',
         'MLHFM lookup has another shape')
    P['feed'] = f; P['feed_stock'] = tgt[f:f + 0x2E].hex(); P['mshfm'] = w(tgt, f + 0x30)
    P['uhfm'] = w(tgt, f - 0x0C); need(tgt[f - 0x0E:f - 0x0C] == b'\xf2\xfd', 'uhfm_w read not found before the MLHFM lookup')
    pid = F.pid_rows(pid_csv) if pid_csv else {}
    for key, code in (('pvdkds', 0x10EF), ('ml', 0x1067), ('nmot', 0x1093)):
        votes = ram_votes(ref, tgt, R[key])
        pa = pid.get(code, (None, None))[1]
        top = votes.most_common(1)[0][0] if votes else None
        if pa is not None:
            need(votes.get(pa, 0) >= 3, '%s_w: PID table says 0x%X but the code does not use it there (%s)' % (key, pa, {hex(k): v for k, v in votes.items()}))
            P[key] = pa
        else:
            need(top is not None and votes[top] * 3 >= sum(votes.values()) * 2, '%s_w not found (%s)' % (key, {hex(k): v for k, v in votes.items()}))
            P[key] = top
        log('%s_w 0x%X (PID table %s, code votes %s)' % (key, P[key], hex(pa) if pa else '-', {hex(k): v for k, v in votes.items()}))
    pu = pid.get(0x10BE, (None, None))[1]
    need(pu is None or pu == P['uhfm'], 'uhfm_w: PID table 0x%X, code 0x%X' % (pu or 0, P['uhfm']))
    # hook: the two instructions that publish the manifold model state
    h = site(ref, tgt, R['hook'], 'model state publish')
    need(tgt[h:h + 2] == b'\xf2\xfc' and tgt[h + 4:h + 6] == b'\xf6\xfc' and tgt[h + 8:h + 12] == b'\xd7\x40\xc1\x00', 'state publish has another shape')
    P['hook'] = h; P['hook_stock'] = tgt[h:h + 8].hex(); P['state'] = w(tgt, h + 2); P['state2'] = w(tgt, h + 6)
    need(P['state2'] == P['state'] + 2 and 0x8000 <= P['state'] < 0xC000, 'model state words are not a DPP2 pair')
    # sensor pair (DSVDGRAD / DSVDOFS of the pre-throttle sensor): gradient word, offset word right after it
    a, n, tot = G.port_cal(ref, tgt, R['pvdk'])
    need(a is not None and n == tot, 'pvdk gradient not found (%s, %d of %d)' % (a, n, tot)); P['pvdk'] = a
    a2, n, tot = G.port_cal(ref, tgt, R['pvdk'] + 2)
    need(a2 == a + 2, 'pvdk offset is not the word after the gradient (%s)' % a2)
    need(0x14000 <= a < 0x18000, 'pvdk pair is not in the DPP1 page')
    P['pvde'] = a - 2
    for key in ('tmax', 'tmin', 'dsu'):
        a, n, tot = G.port_cal(ref, tgt, R[key])
        if a is None: a, n, tot = cal_ties(ref, tgt, R[key])              # twin code (two sensors): every twin must agree
        need(a is not None and n == tot, '%s not found (%s, %d of %d)' % (key, a, n, tot)); P[key] = a
    need(w(tgt, P['dsu']) in (16218, 8109), 'DSUGRAD is neither 16218 nor 8109 (%d)' % w(tgt, P['dsu']))
    # HFM fault checks: the routine has the same shape on every build (only flag words and bit numbers move), so the first
    # site is found by matching and the rest of the routine is walked instruction by instruction next to the reference
    q0 = bit_site(ref, tgt, R['dhfm'][0][0], R['dhfm'][0][1]); d = q0 - R['dhfm'][0][0]
    p = R['dhfm'][0][0] - 0x12; end = R['dhfm'][6][0] + 4                 # through the diagnosis-complete pair and its RETS
    while p < end:
        n = F.isize(ref, p); ro, to = ref[p], tgt[p + d]
        same = (ro & 0x0F == to & 0x0F) if ro & 0x0F in (0x0E, 0x0F) else ro == to
        need(same and F.isize(tgt, p + d) == n, 'HFM fault routine differs from the reference at 0x%X' % (p + d))
        p += n
    P['dhfm'] = []
    for a, kind in R['dhfm'][:7]:
        q = a + d; need(tgt[q] & 0x0F == (0xF if kind == 'F' else 0xE), 'fault bit at 0x%X is not the expected instruction' % q)
        P['dhfm'].append([q, '%02X' % tgt[q], '%02X' % (tgt[q] ^ 1), tgt[q + 1]])
    # the latch / reset trio closes the routine (BSET aggregate ; BCLR complete ; BCLR complete ; RETS). The block before
    # it is compiled differently on the Z builds, so it is found by its own bytes: the same three flags as the sites above
    agg, c1, c2 = P['dhfm'][4], P['dhfm'][5], P['dhfm'][6]
    pat = bytes([int(agg[1], 16), agg[3], int(c1[1], 16), c1[3], int(c2[1], 16), c2[3], 0xDB, 0x00])
    hits = []; i = q0
    while True:
        i = tgt.find(pat, i, q0 + 0x400)
        if i < 0: break
        if i % 2 == 0 and tgt[i - 2:i] == b'\xdb\x00': hits.append(i)
        i += 1
    need(len(hits) == 1, 'latch / reset block of the HFM fault routine not found (%s)' % [hex(x) for x in hits])
    for k in range(3):
        q = hits[0] + 2 * k; P['dhfm'].append([q, '%02X' % tgt[q], '%02X' % (tgt[q] ^ 1), tgt[q + 1]])
    # cave: free 0x44 fill, 108 bytes; the dual pair lives at 0x17CB0 (reserved for SD by the flex layout on every build)
    fill = 0x44
    c = cave or NEWCAVE
    need(free_run(tgt, c - 0x10, len(CAVE) + 0x20, fill), 'cave 0x%X is not free' % c); P['cave'] = c
    need(free_run(tgt, 0x17CB0, 0x10, fill), 'dual pair 0x17CB0 is not free')
    P['dual'] = 0x17CB0
    return P

def cave_bytes(P, dual=False, margin=1600):
    c = bytearray(CAVE)
    def put(o, v): struct.pack_into('<H', c, o, v)
    pair = P['dual'] if dual else P['pvdk']
    O = OPS
    put(O['state'], P['state']); put(O['uhfm'], P['uhfm']); put(O['opG'], 0x4000 | (pair & 0x3FFF)); put(O['opO'], 0x4000 | ((pair + 2) & 0x3FFF))
    put(O['pvdkds'], P['pvdkds']); put(O['margin'], margin); put(O['state1'], P['state']); put(O['state2'], P['state2'])
    ret = P['hook'] + 8; c[O['seg']] = ret >> 16; put(O['ret'], ret & 0xFFFF)
    return bytes(c)

def build(src, P, dual=False, dhfm=True, margin=1600):
    """-> patched image. Refuses a file that is not stock at a site (other than an identical SD already there)."""
    out = bytearray(src)
    def wr(a, data, stock=None):
        data = bytes(data)
        if stock is not None: need(bytes(src[a:a + len(data)]) in (bytes(stock), data), 'site 0x%X is neither stock nor this patch' % a)
        out[a:a + len(data)] = data
    wr(P['kfk'], b'\x80' * 196)
    f = P['feed']; st = bytes.fromhex(P['feed_stock'])
    new = bytearray(st); struct.pack_into('<H', new, 2, P['ml'])
    new[6:0x2A] = b'\xcc\x00' * 18; new[0x2A:0x2E] = b'\xf2\xfc' + struct.pack('<H', P['ml'])
    wr(f, new, st)
    c = cave_bytes(P, dual, margin)
    cur = bytes(src[P['cave']:P['cave'] + len(c)])
    need(set(cur) == {0x44} or cur[:0x08] == c[:0x08], 'cave 0x%X is not free' % P['cave'])
    out[P['cave']:P['cave'] + len(c)] = c
    wr(P['hook'], bytes([0xFA, P['cave'] >> 16]) + struct.pack('<H', P['cave'] & 0xFFFF) + b'\xcc' * 4, bytes.fromhex(P['hook_stock']))
    if dual and set(src[P['dual']:P['dual'] + 4]) == {0x44}: out[P['dual']:P['dual'] + 4] = src[P['pvdk']:P['pvdk'] + 4]
    if dhfm:
        for q, stk, new_, bo in P['dhfm']: wr(q, bytes.fromhex(new_), bytes.fromhex(stk))
        struct.pack_into('<H', out, P['tmax'], 0x7FFF); struct.pack_into('<H', out, P['tmin'], 0x8001)
    return bytes(out)

if __name__ == '__main__':
    t = open(sys.argv[1], 'rb').read()
    print(json.dumps(profile(t, log=lambda *a: print(*a, file=sys.stderr)), indent=1))
