"""Round 5 / A: what a library routine (map / curve lookup, group-axis prelookup) does with its
arguments, from its code: for each argument register used as a pointer, the element loads made
through it (width, sign: lha/lhax or extsb/extsh of the loaded value), and which argument
register (scalar input) those elements are compared with (cmpw / cmplw / subf). Calls made by
the routine are followed with the argument mapping carried (values interpolation is often a
tail routine, e.g. 10F534 -> 10CE04 in P010E500).
"""
import struct, functools


def sx16(v): return v - 0x10000 if v & 0x8000 else v


@functools.lru_cache(None)
def analyse(img_id, T, depth=0):
    img = IMGS[img_id]
    return _analyse(img, T, {r: r for r in range(3, 11)}, depth)


IMGS = {}


def _analyse(img, T, argmap, depth):
    """argmap: reg -> original argument register of the outer call.
    -> {arg: dict(loads=set((bits, signed, offkind)), cmp=set(input args), insign=set())}"""
    st = {}   # reg -> ('a', arg) pointer/arg value, ('p', arg) derived pointer, ('e', arg, bits, signed, pc), ('i', arg, signed) scalar
    for r, a in argmap.items(): st[r] = ('a', a)
    res = {}
    def R(a): return res.setdefault(a, dict(el={}, cmp=set(), insign=set()))
    pc = T; maxfwd = T; n = 0
    while n < 400:
        n += 1
        if not 0 <= pc <= len(img) - 4: break
        w = struct.unpack_from('>I', img, pc)[0]
        op = w >> 26; rd = (w >> 21) & 31; ra = (w >> 16) & 31; rb = (w >> 11) & 31; imm = w & 0xFFFF
        g = st.get
        def ptr(x):
            return x[1] if x and x[0] in ('a', 'p') else None
        if op in (34, 35, 40, 41, 42, 43):
            bits = 8 if op in (34, 35) else 16; sg = op in (42, 43)
            p = ptr(g(ra))
            if p is not None:
                st[rd] = ('e', p, bits, sg, pc); R(p)['el'][pc] = (bits, sg)
                if op in (35, 41, 43): st[ra] = ('p', p)
            else: st.pop(rd, None)
        elif op == 14 and ra:
            x = g(ra)
            if imm == 0 and x: st[rd] = x
            elif ptr(x) is not None: st[rd] = ('p', ptr(x))
            else: st.pop(rd, None)
        elif op == 31:
            xo = (w >> 1) & 0x3FF
            A, B = g(ra), g(rb)
            if xo in (87, 279, 343, 119, 311, 375):   # lbzx lhzx lhax (+u)
                bits = 8 if xo in (87, 119) else 16; sg = xo in (343, 375)
                p = ptr(A) if ptr(A) is not None else ptr(B)
                if p is not None:
                    st[rd] = ('e', p, bits, sg, pc); R(p)['el'][pc] = (bits, sg)
                else: st.pop(rd, None)
            elif xo == 266:   # add
                p = ptr(A) if ptr(A) is not None else ptr(B)
                if p is not None: st[rd] = ('p', p)
                else: st.pop(rd, None)
            elif xo in (954, 922):   # extsb / extsh rA, rS
                x = g(rd)
                if x and x[0] == 'e':
                    st[ra] = ('e', x[1], x[2], True, x[4]); R(x[1])['el'][x[4]] = (x[2], True)
                elif x and x[0] == 'a': st[ra] = ('i', x[1], True); R(x[1])['insign'].add(True)
                else: st.pop(ra, None)
            elif xo == 444 and rd == rb:
                if g(rd): st[ra] = g(rd)
                else: st.pop(ra, None)
            elif xo in (0, 32, 40):   # cmp, cmpl, subf
                for X, Y in ((A, B), (B, A)):
                    if X and X[0] == 'e' and Y and Y[0] in ('a', 'i'):
                        R(X[1])['cmp'].add(Y[1])
                if xo == 40: st.pop(rd, None)
            elif xo == 339: st.pop(rd, None)
            else:
                if xo in (824, 28, 60, 124, 284, 316, 412, 476, 24, 536, 792, 954, 922, 444, 26):
                    st.pop(ra, None)
                else:
                    st.pop(rd, None)
        elif op == 18:
            li = w & 0x3FFFFFC
            if li & 0x2000000: li -= 0x4000000
            tgt = pc + li
            if w & 1:
                if depth < 2:
                    am = {r: g(r)[1] for r in range(3, 11) if g(r) and g(r)[0] in ('a',)}
                    sub = _analyse(img, tgt, am, depth + 1)
                    for a, d in sub.items():
                        R(a)['el'].update(d['el']); R(a)['cmp'] |= d['cmp']; R(a)['insign'] |= d['insign']
                for r in (0,) + tuple(range(3, 13)): st.pop(r, None)
            else:
                if tgt > pc: maxfwd = max(maxfwd, tgt)
                if tgt > pc and not (w & 1): pass
        elif op == 16:
            tgt = pc + sx16(w & 0xFFFC)
            if tgt > pc: maxfwd = max(maxfwd, tgt)
        elif op == 19 and ((w >> 1) & 0x3FF) == 16 and ((w >> 21) & 31) == 20:   # blr
            if pc >= maxfwd: break
        elif op in (21, 24, 25, 28, 29, 7, 8, 12, 13):
            dst = ra if op in (21, 24, 25, 28, 29) else rd
            st.pop(dst, None)
        elif op in (32, 33):
            st.pop(rd, None)
        pc += 4
    return {a: d for a, d in res.items() if a in argmap.values()}


def sig(prog, img, T):
    IMGS[prog] = img
    return analyse(prog, T)
