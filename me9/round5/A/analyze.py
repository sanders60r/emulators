"""Round 5 / A: code evidence for the conversion of the 'unproven' XDF objects.
For every unproven row of out/xdf_conversions_2026-12-17.csv, every disputed part (z / x / y) is
traced in its program's code (sym.py) from each site that forms its address.
Scalars: load width / sign at the load, relations with RAM variables named by the A2L placement
(ME9_Disasm/out/a2l, symbols.csv) whose Ford A2L conversion (a2lconv) gives the unit.
Tables: the lookup routine called with the table (lookup.py) gives element size / sign of each
axis and of the values, the input RAM variable of each axis and the RAM variable that receives
the result.
    python analyze.py [PROG ...] --pkl out.pkl
"""
import os, sys, csv, re, pickle, functools, collections, argparse
from fractions import Fraction as Fr
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ctx, sym, a2lconv, xdfcheck, names
DIS = ctx.DIS
CSV = os.path.join(ctx.ME9, 'out', 'xdf_conversions_2026-12-17.csv')


@functools.lru_cache(None)
def ramnames(prog):
    d = {}
    for r in csv.DictReader(open(os.path.join(DIS, prog, 'symbols.csv'))):
        if r['kind'] == 'ram': d[int(r['address'], 16)] = r['name'].split('.')[0]
    for r in csv.DictReader(open(os.path.join(DIS, 'a2l', '%s_a2l_ram.csv' % prog))):
        d[int(r['address'], 16)] = r['name']
    return d


@functools.lru_cache(None)
def a2lidx():
    ms = dict(a2lconv.load(a2lconv.A2LS[0]))
    for k, v in a2lconv.load(a2lconv.A2LS[1]).items(): ms.setdefault(k, v)
    flat = collections.defaultdict(list)
    for k, v in ms.items(): flat[k.replace('_', '')].append(v)
    return ms, flat


def ramconv(name):
    """Ford A2L measurement entry for a RAM name (exact, else unique match without underscores)"""
    if not name: return None
    name = name.rstrip('~')
    ms, flat = a2lidx()
    e = ms.get(name.lower())
    if e: return e
    c = flat.get(name.lower().replace('_', ''))
    return c[0] if c and len(c) == 1 else None


def ramname_fn(prog):
    R = ramnames(prog)
    def f(ea):
        n = R.get(ea)
        if n: return n
        c = names.carried(prog, ea)
        return c[0] + '~' if c and len(c[2]) >= 2 else None   # '~': name carried by code matching from at least 2 other programs
    return f


@functools.lru_cache(None)
def xdf_objs(xdf):
    return list(xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, xdf)))


@functools.lru_cache(None)
def a2l_parts(xdf):
    xdfcheck.check_xdf(os.path.join(xdfcheck.XDFDIR, xdf), a2lconv.A2LS[0])
    return {k[1]: v for k, v in xdfcheck.A2LPART.items() if k[0] == xdf}


SIZEW = {'UBYTE': 8, 'SBYTE': 8, 'UWORD': 16, 'SWORD': 16, 'ULONG': 32, 'SLONG': 32}


def backscan(img, s, n=16):
    """start of the straight-line code before s: up to n instructions back, not past a blr,
    an unconditional branch or a call"""
    a = s
    for _ in range(n):
        w = int.from_bytes(img[a - 4:a], 'big')
        if w == 0x4E800020 or (w >> 26) == 18 or w >> 16 == 0x9421: break   # blr, b/bl, stwu r1
        a -= 4
    return a


def scalar_events(prog, addr, objname, size=8):
    """[(site, load (bits, signed) or None, events)] for each site forming addr"""
    img = ctx.image(prog); out = []
    for s in ctx.by_target(prog).get(addr, []):
        if not isinstance(s, int): out.append((s, None, [('ptrref', s)])); continue
        w = int.from_bytes(img[s:s + 4], 'big'); op = w >> 26; rd = (w >> 21) & 31
        ld = None
        if op in sym.LOADS:
            bits, sg = sym.LOADS[op]; ld = [bits, sg]
        elif op != 14:
            out.append((s, None, [('other', s, op)])); continue
        start = backscan(img, s)
        ev = sym.run(img, start, {2: ctx.r2(prog)}, ramname_fn(prog), steps=50 + (s - start) // 4,
                     cal=(addr, addr + max(1, size // 8), objname))
        out.append((s, ld, ev))
    return out


def eq_from(rel, F, O):
    """relation -> (factor, offset or None) of the calibration's raw value"""
    kind = rel[0]
    c, r = rel[1], rel[2]
    if kind in ('cmp', 'store'):
        if c.a < 0:   # K - C compared / stored: C is an amount subtracted -> a difference
            return F * float(-c.a / r.a), 0.0
        k = F * float(c.a / r.a); o = F * float((c.b - r.b) / r.a) + O
        return k, o
    if kind == 'add':
        if c.b or r.b: return None
        return F * float(c.a / r.a), 0.0
    if kind == 'sub':
        if c.b or r.b: return None
        return F * float(c.a / r.a), (0.0 if O == 0 else None)
    return None


def fmt_eq(k, o):
    if o is None: return 'X*%.10g (offset open)' % k
    return 'X*%.10g%s' % (k, '' if abs(o) < 1e-9 else '%+.10g' % o)


def disputed(wrong):
    """{'z'|'x'|'y': text} from the 'wrong' column"""
    out = {}
    for p in re.split(r'; (?=value:|x axis|y axis)', wrong):
        k = 'z' if p.startswith('value') else ('x' if p.startswith('x axis') else ('y' if p.startswith('y axis') else None))
        if k: out[k] = out.get(k, '') + p
    return out


def matches(d, txt):
    """is this XDF instance (several objects can share a name) the one the dispute text describes"""
    m = re.search(r'(\d+) bit, A2L', txt)
    if m and int(m.group(1)) != d['bits']: return False
    m = re.search(r'\b(unsigned|signed), A2L', txt)
    if m and (m.group(1) == 'signed') != d['signed']: return False
    m = re.search(r"'([^']*)' = x", txt) or re.search(r"equation '([^']*)' not linear", txt)
    if m and m.group(1) != d['eq']: return False
    return True


def scalar_proof(prog, part, objname):
    """facts proven by code for a scalar: dict(bits, signed, eqs=[(k, o, evidence)], notes=[])"""
    f = dict(bits=set(), signed=set(), eqs=[], notes=[], sites=[])
    R = ramnames(prog)
    for s, ld, ev in scalar_events(prog, part['addr'], objname, part['bits']):
        if not isinstance(s, int): f['notes'].append('pointer ref'); continue
        f['sites'].append(s)
        if ld: f['bits'].add(ld[0])
        if ld and ld[0] == 16 and ld[1]: f['signed'].add((True, 'lha@%X' % s))
        for e in ev:
            if e[0] == 'use' and e[3] and e[3] < 32:
                f['signed'].add((bool(e[2]), '%s@%X' % ('ext' if e[2] else 'zext-use', e[1])))
            elif e[0] in ('cmp', 'store', 'add', 'sub'):
                c = e[2]
                if not (isinstance(c, sym.Lin) and c.kind == 'C'): continue
                if e[0] == 'store':
                    r = sym.Lin('R', e[3], w=e[4]); nm = e[3][0]; ea = e[3][1]; rw = e[4]
                else:
                    r = e[3]; nm, ea = r.name; rw = r.w
                conv = ramconv(nm)
                tag = '%s %s@%X' % (e[0], nm or '0x%X' % ea, e[1])
                if not conv or not conv['lin']:
                    f['notes'].append(tag + (' (no A2L conversion)' if nm else ' (unnamed RAM)')); continue
                if SIZEW.get(conv['dtype']) != rw:
                    f['notes'].append(tag + ' (width %s vs A2L %s)' % (rw, conv['dtype'])); continue
                q = eq_from((e[0], c, r), conv['lin'][0], conv['lin'][1])
                if q: f['eqs'].append((q[0], q[1], '%s [%s %s]' % (tag, conv['dtype'], conv['conv'])))
            elif e[0] == 'call':
                for k, v in e[3].items():
                    if isinstance(v, sym.Lin) and v.kind in ('C', 'P') and v.name[0] == objname:
                        f['notes'].append('arg r%d of %X@%X' % (k, e[2], e[1]))
    return f


def close(a, b, rel=2e-3): return abs(a - b) <= rel * max(abs(a), abs(b)) + 1e-9


def decide(part, a2lkeep, facts):
    """-> (verdict, proven_eq, evidence) for one disputed scalar part"""
    xl = xdfcheck.lin_of(part['eq'])
    (asz, asg), alin, aconv = a2lkeep if a2lkeep else ((None, None), None, None)
    ev = []; diffs = []; proven = []; open_ = []
    # size
    if len(facts['bits']) == 1:
        b = next(iter(facts['bits']))
        ev.append('loaded %d-bit at %s' % (b, ','.join('%X' % s for s in facts['sites'][:3])))
        (diffs if b != part['bits'] else proven).append('size')
        bits = b
    else:
        bits = part['bits']
        if facts['bits']: ev.append('loads of sizes %s' % sorted(facts['bits']))
        open_.append('size')
    # sign
    sg = {x[0] for x in facts['signed']}
    if len(sg) == 1:
        s = next(iter(sg)); ev.append(('signed' if s else 'unsigned') + ' (%s)' % ','.join(sorted(x[1] for x in facts['signed'])[:3]))
        (diffs if s != part['signed'] else proven).append('sign')
        signed = s
    else:
        signed = part['signed']
        if sg: ev.append('mixed sign use %s' % sorted(x[1] for x in facts['signed'])[:4])
        open_.append('sign')
    # factor
    eqs = facts['eqs']
    k = None
    if eqs:
        ks = [e for e in eqs if e[1] is not None] or eqs
        k0 = ks[0]
        agree = all(close(e[0], k0[0]) and (e[1] is None or k0[1] is None or abs(e[1] - k0[1]) < 1e-3 + 1e-3 * abs(k0[1])) for e in eqs)
        if agree:
            k = k0
            ev.append('; '.join(sorted({e[2] for e in eqs})[:3]) + ' -> ' + fmt_eq(k0[0], k0[1]))
            if xl and close(xl[0], k0[0]) and (k0[1] is None or abs(xl[1] - k0[1]) < 1e-3 + 1e-3 * abs(k0[1])): proven.append('factor')
            else: diffs.append('factor')
        else:
            ev.append('conflicting relations: ' + '; '.join('%s->%s' % (e[2], fmt_eq(e[0], e[1])) for e in eqs[:4]))
            open_.append('factor')
    else:
        open_.append('factor')
    if facts['notes']: ev.append('other uses: ' + '; '.join(sorted(set(facts['notes']))[:4]))
    typ = ('S' if signed else 'U') + {8: 'BYTE', 16: 'WORD', 32: 'LONG'}.get(bits, '?')
    if k: peq = fmt_eq(k[0], k[1] if k[1] is not None else (xl[1] if xl else 0))
    else: peq = '?'
    proven_eq = '%s %s' % (typ, peq)
    return proven, diffs, open_, proven_eq, ' | '.join(ev)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('progs', nargs='*'); ap.add_argument('--pkl')
    a = ap.parse_args()
    rows = [r for r in csv.DictReader(open(CSV)) if r['verdict'] == 'unproven']
    out = []
    for xdf in sorted({r['xdf'] for r in rows}):
        prog = ctx.XDF2PROG[xdf]
        if a.progs and prog not in a.progs: continue
        keep = a2l_parts(xdf)
        objs = collections.defaultdict(list)
        for n, t, k, info in xdf_objs(xdf): objs[n].append(info)
        done = set()
        for r in rows:
            if r['xdf'] != xdf or r['name'] in done: continue
            done.add(r['name'])
            for info in objs[r['name']]:
                for p, txt in disputed(r['wrong']).items():
                    if p not in info: continue
                    d = info[p]
                    if not matches(d, txt): continue
                    if r['type'] == 'VALUE' or d['n'] == 1:
                        facts = scalar_proof(prog, d, r['name'])
                        res = decide(d, keep.get(r['name'], {}).get(p), facts)
                    else:
                        facts = table_proof(prog, r['name'], info, p)
                        res = decide(d, keep.get(r['name'], {}).get(p), facts)
                    out.append(dict(xdf=xdf, name=r['name'], part=p, type=r['type'], wrong=txt, cur=d['eq'], info=d, res=res, prog=prog))
        print(xdf, len(out), file=sys.stderr)
    if a.pkl: pickle.dump(out, open(a.pkl, 'wb'))
    return out




import routine


def table_calls(prog, objname, info):
    """[(site, call pc, target, args{reg: Lin}, events after the call)] for calls that get a
    pointer into the object's record"""
    img = ctx.image(prog)
    lo = min(d['addr'] for d in info.values()) - 4
    hi = max(d['addr'] + d['n'] * d['bits'] // 8 for d in info.values())
    out = []; seen = set()
    for a in range(lo, hi):
        for s in ctx.by_target(prog).get(a, []):
            if not isinstance(s, int): continue
            w = int.from_bytes(img[s:s + 4], 'big'); op = w >> 26; rd = (w >> 21) & 31
            if op != 14: continue
            start = backscan(img, s)
            ev = sym.run(img, start, {2: ctx.r2(prog)}, ramname_fn(prog), steps=40 + (s - start) // 4, cal=(lo, hi, objname))
            for i, e in enumerate(ev):
                if e[0] == 'call' and e[1] not in seen and any(isinstance(v, sym.Lin) and v.kind == 'P' for v in e[3].values()):
                    seen.add(e[1])
                    out.append((s, e[1], e[2], e[3], [x for x in ev[i + 1:] if x[0] == 'store' and isinstance(x[2], sym.Lin) and x[2].kind == 'F' and x[2].name == ('ret', e[2])]))
    return out


def table_proof(prog, objname, info, part):
    """facts for table part ('x', 'y', 'z'): bits/signed of its elements from the lookup routine,
    and the factor from the axis input variable (x/y) or the variable the result is stored to (z)"""
    img = ctx.image(prog)
    d = info[part]
    f = dict(bits=set(), signed=set(), eqs=[], notes=[], sites=[])
    starts = sorted(dd['addr'] for dd in info.values())
    ps = sorted(info.values(), key=lambda dd: dd['addr'])
    contig = all(0 <= q['addr'] - (p_['addr'] + p_['n'] * p_['bits'] // 8) <= 1 for p_, q in zip(ps, ps[1:]))
    for s, cpc, T, args, stores in table_calls(prog, objname, info):
        sig = routine.sig(prog, img, T)
        for reg, v in args.items():
            if not (isinstance(v, sym.Lin) and v.kind == 'P'): continue
            a = int(v.b)
            own = (a == d['addr'])
            # record pointer: count header(s) (1, 2 or 4 bytes) right before this axis, or before
            # the first part of a contiguous record (header, axes, values)
            rec = reg in sig and (a in (d['addr'] - 1, d['addr'] - 2) or (contig and a in (starts[0] - 1, starts[0] - 2, starts[0] - 4)))
            if not (own or rec): continue
            S = sig.get(reg)
            if not S or not S['el']: f['notes'].append('r%d of %X@%X: no element loads seen' % (reg, T, cpc)); continue
            el = set(S['el'].values())
            tag = '%X@%X r%d' % (T, cpc, reg)
            if rec and len(el) > 1: f['notes'].append(tag + ' record, element types %s' % sorted(el)); continue
            if not own and part == 'z' and S['cmp'] and not rec: continue
            f['sites'].append(cpc)
            for b_, sg in el:
                f['bits'].add(b_); f['signed'].add((sg, tag))
            if part in ('x', 'y') and (own or rec) and S['cmp']:
                ins = sorted(S['cmp'])
                if rec and not own and len(ins) > 1:
                    # record map routine: inputs in argument order go with the axes in record order
                    axes = sorted(q for q in ('x', 'y') if q in info)
                    axes.sort(key=lambda q: info[q]['addr'])
                    ins = [ins[axes.index(part)]] if part in axes and axes.index(part) < len(ins) else []
                for ir in ins:
                    iv = args.get(ir)
                    if isinstance(iv, sym.Lin) and iv.kind == 'R':
                        nm, ea = iv.name; conv = ramconv(nm)
                        t2 = 'input r%d = %s' % (ir, nm or '0x%X' % ea)
                        if conv and conv['lin'] and SIZEW.get(conv['dtype']) == iv.w:
                            c = sym.Lin('C', objname)
                            q = eq_from(('cmp', c, iv), *conv['lin'])
                            f['eqs'].append((q[0], q[1], '%s %s [%s %s]' % (tag, t2, conv['dtype'], conv['conv'])))
                        else: f['notes'].append(tag + ' ' + t2 + (' no A2L conversion' if nm else ' unnamed'))
                    else: f['notes'].append(tag + ' input r%d not a RAM variable' % ir)
            if part == 'z' and (own and not S['cmp'] or rec):
                for st in stores:
                    nm, ea = st[3]; conv = ramconv(nm); fl = st[2]
                    t2 = 'result -> %s' % (nm or '0x%X' % ea)
                    if conv and conv['lin'] and SIZEW.get(conv['dtype']) == st[4]:
                        q = eq_from(('store', fl, sym.Lin('R', st[3])), *conv['lin'])
                        f['eqs'].append((q[0], q[1], '%s %s [%s %s]' % (tag, t2, conv['dtype'], conv['conv'])))
                    else: f['notes'].append(tag + ' ' + t2 + (' no A2L conversion' if nm else ' unnamed'))
    return f


if __name__ == '__main__':
    main()
