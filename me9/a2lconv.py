"""Measurement conversions from the two ME9 (ME90) A2Ls in the archive (Ford P050F100 and
P040C600): name -> data type, conversion (linear factor / offset when RAT_FUNC is linear),
unit, description, address. Bosch names and quantisations are shared across ME9 programs, so
these are the reference for the Volvo logging channels of the same name."""
import re, os, functools

A2LS = [r'D:\Foundation\ECU_File_Archive\A2L Files\ME9\_Software not named\focus.a2l',
        r'D:\Foundation\ECU_File_Archive\A2L Files\_Volvo not confirmed\Focus ST 382957 P040C600.a2l']
SIZE = {'UBYTE': (1, False), 'SBYTE': (1, True), 'UWORD': (2, False), 'SWORD': (2, True),
        'ULONG': (4, False), 'SLONG': (4, True)}


def _blocks(text, kind):
    for m in re.finditer(r'/begin %s(.*?)/end %s' % (kind, kind), text, re.S):
        yield m.group(1)


@functools.lru_cache(None)
def load(path):
    t = open(path, encoding='latin-1').read()
    cm = {}
    for b in _blocks(t, 'COMPU_METHOD'):
        tok = re.findall(r'"[^"]*"|\S+', b)
        name, kind, unit = tok[0], tok[2], tok[4].strip('"')
        m = re.search(r'COEFFS\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)', b)
        lin = None
        if kind == 'RAT_FUNC' and m:
            a, bb, c, d, e, f = map(float, m.groups())
            if a == 0 and d == 0 and e == 0 and bb != 0:
                lin = (f / bb, -c / bb)          # phys = raw * f / b - c / b
        elif kind == 'IDENTICAL':
            lin = (1.0, 0.0)
        cm[name] = dict(kind=kind, unit=unit, lin=lin)
    ms = {}
    for b in _blocks(t, 'MEASUREMENT'):
        tok = re.findall(r'"[^"]*"|\S+', b)
        name, desc, dtype, conv = tok[0], tok[1].strip('"'), tok[2], tok[3]
        a = re.search(r'ECU_ADDRESS\s+(0x[0-9A-Fa-f]+)', b)
        bm = re.search(r'BIT_MASK\s+(0x[0-9A-Fa-f]+)', b)
        c = cm.get(conv, {})
        ms[name.lower()] = dict(name=name, desc=desc, dtype=dtype, conv=conv, kind=c.get('kind'),
                                unit=c.get('unit'), lin=c.get('lin'),
                                address=int(a.group(1), 16) if a else None,
                                bitmask=int(bm.group(1), 16) if bm else None)
    return ms


def lookup(name):
    """[(a2l file name, entry)] for every A2L that has the measurement."""
    out = []
    for p in A2LS:
        e = load(p).get(name.lower())
        if e: out.append((os.path.basename(p), e))
    return out


if __name__ == '__main__':
    import sys
    for n in sys.argv[1:]:
        for f, e in lookup(n): print(f, e)
