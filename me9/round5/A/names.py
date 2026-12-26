"""Round 5 / A: names for RAM variables the A2L placement left unnamed in a program, carried from
the other ME9 programs (8 Volvo + the Focus RS PS50F100) by code matching: every r13-relative
access of the address is matched to the other program by its masked instruction window
(xdfcheck/port.py mask: immediates and branch offsets masked, 4 before / 4 after); the address
accessed there is named by that program's placement. The name is used when all matched votes
agree (at least 2 accesses matched, or 1 when the address has only one access).
"""
import os, sys, csv, struct, functools, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ctx
sys.path.insert(0, os.path.join(ctx.ME9, 'xdfcheck'))
from port import mask
PROGS = ['P010BB00', 'P010C900', 'P010CA10', 'P010D500', 'P010D600', 'P010E300', 'P010E500', 'P010G210', 'P020G200', 'PS50F100']
LO, HI = -4, 5
R13 = 0x7ffff0
MEM = (32, 33, 34, 35, 40, 41, 42, 43, 36, 37, 38, 39, 44, 45)


@functools.lru_cache(None)
def own_names(prog):
    d = {}
    sp = os.path.join(ctx.DIS, prog, 'symbols.csv')
    if os.path.exists(sp):
        for r in csv.DictReader(open(sp)):
            if r['kind'] == 'ram': d[int(r['address'], 16)] = r['name'].split('.')[0]
    for r in csv.DictReader(open(os.path.join(ctx.DIS, 'a2l', '%s_a2l_ram.csv' % prog))):
        d[int(r['address'], 16)] = r['name']
    return d


@functools.lru_cache(None)
def r13_index(prog):
    """(masked words, {ea: [word index]}, {window key: [word index]})"""
    img = ctx.image(prog)
    n = min(len(img), 0x1C0000) // 4
    W = struct.unpack('>%dI' % n, img[:n * 4])
    M = [mask(v) for v in W]
    by_ea = collections.defaultdict(list); by_key = collections.defaultdict(list)
    for i, v in enumerate(W):
        if (v >> 26) in MEM and ((v >> 16) & 31) == 13:
            imm = v & 0xFFFF; imm = imm - 0x10000 if imm & 0x8000 else imm
            ea = (R13 + imm) & 0xFFFFFFFF
            by_ea[ea].append(i)
            if i + LO >= 0 and i + HI <= n: by_key[tuple(M[i + LO:i + HI])].append(i)
    return W, M, by_ea, by_key


@functools.lru_cache(None)
def carried(prog, ea):
    """(name, votes, source programs) or None"""
    W, M, by_ea, _ = r13_index(prog)
    votes = collections.Counter(); src = set(); n = 0; rep = {}
    for i in by_ea.get(ea, []):
        k = tuple(M[i + LO:i + HI]); n += 1
        for other in PROGS:
            if other == prog: continue
            W2, M2, _, by_key2 = r13_index(other)
            c = by_key2.get(k, [])
            if len(c) != 1: continue
            v = W2[c[0]]; imm = v & 0xFFFF; imm = imm - 0x10000 if imm & 0x8000 else imm
            nm = own_names(other).get((R13 + imm) & 0xFFFFFFFF)
            if nm: votes[nm.lower().replace('_', '')] += 1; src.add(other); rep.setdefault(nm.lower().replace('_', ''), set()).add(nm)
    if not votes: return None
    if len(votes) > 1: return None
    (k, c), = votes.items()
    nm = sorted(rep[k], key=lambda x: (-x.count('_'), x))[0]
    if c < 2 and n > 1: return None
    return nm, c, sorted(src)
