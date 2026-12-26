"""Round 5 / A: code context of XDF calibration objects (ME9).
Loads a program image, finds every code site that forms the address of a calibration object
(xdfcheck/refs.py static_refs: r2-relative, lis/addi, base registers, 32-bit pointers), and
disassembles a window around it with RAM addresses named from ME9_Disasm/out/a2l/<prog>_a2l_ram.csv
and the Ford A2L conversion (a2lconv) of that name.
    python ctx.py PROG NAME|0xADDR [before after]
"""
import os, sys, csv, struct, functools, re
HERE = os.path.dirname(os.path.abspath(__file__))
ME9 = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ME9); sys.path.insert(0, os.path.join(ME9, 'xdfcheck'))
import refs, a2lconv, xdfcheck
import capstone
DIS = r'D:\Foundation\ME9_Disasm\out'
R2 = {'P010BB00': 0x5c9ff0, 'P020G200': 0x5c9ff0}
XDF2PROG = dict(xdfcheck.BINS); XDF2PROG['ME9_V70_S27438.xdf'] = 'P020G200'
PROG2XDF = {}
for k, v in XDF2PROG.items(): PROG2XDF.setdefault(v, []).append(k)
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)


@functools.lru_cache(None)
def image(prog):
    sys.path.insert(0, r'D:\Foundation\ME9_Disasm'); import progs
    return open(progs.PROGS[prog], 'rb').read()


def r2(prog): return R2.get(prog, 0x5cb1f0)


@functools.lru_cache(None)
def sites(prog):
    """code address -> calibration address (all sites)"""
    s = {}; refs.static_refs(image(prog), r2(prog), sites=s); return s


@functools.lru_cache(None)
def by_target(prog):
    d = {}
    for site, a in sites(prog).items(): d.setdefault(a, []).append(site)
    return d


@functools.lru_cache(None)
def ram(prog):
    d = {}
    for r in csv.DictReader(open(os.path.join(DIS, 'a2l', '%s_a2l_ram.csv' % prog))):
        d.setdefault(int(r['address'], 16), r['name'])
    return d


def conv(name):
    e = a2lconv.load(a2lconv.A2LS[0]).get(name.lower()) or a2lconv.load(a2lconv.A2LS[1]).get(name.lower())
    if not e: return None
    return '%s %s %s' % (e['dtype'], e['conv'], 'x*%.8g%+g' % e['lin'] if e['lin'] else e['kind'])


@functools.lru_cache(None)
def objects(xdf):
    return {n: info for n, t, k, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, xdf))}


def ramname(prog, a):
    """name of RAM address a (also inside a word: name+off)"""
    R = ram(prog)
    for o in (0, 1, 2, 3):
        if a - o in R: return R[a - o] + ('' if o == 0 else '+%d' % o)
    return None


def dis(prog, start, end, mark=()):
    img = image(prog); S = sites(prog); out = []
    for ins in md.disasm(img[start:end], start):
        note = ''
        ops = ins.op_str
        m = re.search(r'(-?0x[0-9a-f]+|-?\d+)\(r(2|13)\)', ops)
        if m:
            off = int(m.group(1), 0); base = r2(prog) if m.group(2) == '2' else 0x7ffff0
            ea = (base + off) & 0xFFFFFFFF
            if m.group(2) == '13':
                n = ramname(prog, ea); note = '%X %s %s' % (ea, n or '?', conv(n.split('+')[0]) if n else '')
        if ins.address in S: note += ' CAL %X' % S[ins.address]
        out.append('%s%06X %-8s %-28s %s' % ('>' if ins.address in mark else ' ', ins.address, ins.mnemonic, ops, note))
    return out


def calname(prog, a):
    """XDF object names at calibration address a"""
    out = []
    for x in PROG2XDF.get(prog, []):
        for n, info in objects(x).items():
            for p, d in info.items():
                if d['addr'] == a: out.append('%s.%s' % (n, p))
    return out


if __name__ == '__main__':
    prog, what = sys.argv[1], sys.argv[2]
    b, a = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (16, 40)
    if what.startswith('0x'): addrs = [int(what, 16)]
    else:
        info = objects(PROG2XDF[prog][0])[what]
        for p, d in info.items(): print(p, '%X' % d['addr'], d)
        addrs = sorted({d['addr'] for d in info.values()})
    for ad in addrs:
        for s in by_target(prog).get(ad, []):
            print('==== %X site %s' % (ad, s))
            if isinstance(s, int): print('\n'.join(dis(prog, s - 4 * b, s + 4 * a, (s,))))
