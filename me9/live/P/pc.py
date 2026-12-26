"""Shared helpers for live/P: images, r2/r13, access sites with disassembly, routine entry,
xport-window carry Focus -> P010G210 (round5/D/carry.py rules)."""
import os, sys, struct, collections, capstone
ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9); sys.path.insert(0, os.path.join(ME9, 'round5', 'D'))
import xport, enginerun, carry

FOCUS = carry.FOCUS
G210 = dict(enginerun.programs())['P010G210']
R13 = 0x7FFFF0
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
_I = {}


def img(k):
    if k not in _I:
        f = open(FOCUS if k == 'F' else G210, 'rb').read()
        _I[k] = (f, carry.r2of(f))
    return _I[k]


def st(f, pc):
    w, = struct.unpack_from('>I', f, pc); return 'st' if (w >> 26) in (36, 37, 38, 39, 44, 45, 52, 53, 54, 55) else 'ld'


def access(k, addrs):
    """{addr: [(pc, 'ld'|'st')]}"""
    f, r2 = img(k)
    s = xport.sites(f, r2, R13, set(addrs))
    return {a: [(pc, st(f, pc)) for pc in s.get(a, [])] for a in addrs}


def dis(k, a, n=1, before=0):
    f, _ = img(k)
    return ['%06X %-8s %s' % (i.address, i.mnemonic, i.op_str) for i in md.disasm(f[a - 4 * before:a + 4 * n], a - 4 * before)]


def entry(k, pc, back=4096):
    f, _ = img(k)
    for j in range(back):
        p = pc - 4 * j
        if p < 0: break
        if f[p] == 0x94 and f[p + 1] == 0x21 and f[p + 2] & 0x80: return p
    return None


_IX = {}


def carry_addr(addr, src='F', dst='G'):
    """votes {dst address: [(src pc, dst pc)]} for every src access of addr (xport window, unique hit)."""
    fs, r2s = img(src); fd, r2d = img(dst)
    if dst not in _IX: _IX[dst] = xport.index(fd)
    v = collections.defaultdict(list)
    for pc in xport.sites(fs, r2s, R13, {addr}).get(addr, []):
        w = xport.window(fs, pc)
        if w is None: continue
        h = xport.find(_IX[dst], w)
        if len(h) != 1: continue
        ta = xport.ea_at(fd, h[0], r2d, R13)
        if ta is not None: v[ta].append((pc, h[0]))
    return v


def ctxlen(pa, pb, a='F', b='G', maxext=160):
    """Contiguous run of equal words around a@pa / b@pb, displacements / immediates / branch
    targets masked as in round5/C/resolve.mask (site included); (back, fwd, total)."""
    sys.path.insert(0, os.path.join(ME9, 'round5', 'C'))
    from resolve import mask
    fa, _ = img(a); fb, _ = img(b)
    W = lambda f, p: mask(struct.unpack_from('>I', f, p)[0])
    if W(fa, pa) != W(fb, pb): return 0, 0, 0
    k = 1
    while k <= maxext and W(fa, pa - 4 * k) == W(fb, pb - 4 * k): k += 1
    back = k - 1; k = 1
    while k <= maxext and W(fa, pa + 4 * k) == W(fb, pb + 4 * k): k += 1
    return back, k - 1, back + k


def shape(ins):
    """register-renaming-insensitive form of one instruction: mnemonic + operand kinds; r1/r2/r13
    kept (stack, small-data bases), other registers -> r, numbers -> #."""
    import re
    ops = re.sub(r'\br(?!(1|2|13)\b)\d+\b', 'r', ins.op_str)
    ops = re.sub(r'-?0x[0-9a-f]+|-?\b\d+\b', '#', ops)
    return ins.mnemonic + ' ' + ops


def routine(k, e, maxlen=4000):
    """instructions of the routine at entry e, up to the next prologue (stwu r1,-n(r1))."""
    f, _ = img(k); out = []
    for j, i in enumerate(md.disasm(f[e:e + 4 * maxlen], e)):
        if j and f[i.address] == 0x94 and f[i.address + 1] == 0x21 and f[i.address + 2] & 0x80: break
        out.append(i)
    return out


def align(ea, eb, a='F', b='G'):
    """difflib alignment of two routines by shape; returns ({a pc: b pc} for equal blocks, ratio,
    len a, len b)."""
    import difflib
    A, B = routine(a, ea), routine(b, eb)
    sa, sb = [shape(i) for i in A], [shape(i) for i in B]
    sm = difflib.SequenceMatcher(None, sa, sb, autojunk=False)
    m = {}
    for t, i1, i2, j1, j2 in sm.get_opcodes():
        if t == 'equal':
            for d in range(i2 - i1): m[A[i1 + d].address] = B[j1 + d].address
    return m, sm.ratio(), len(A), len(B)


def ea(k, p):
    f, r2 = img(k); return xport.ea_at(f, p, r2, R13)
