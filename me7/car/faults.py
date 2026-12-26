"""List the 50GPHJ fault-path status words (SFPxxx, VIDA PID names) that are set in a Car."""
import csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import R
from paths import LIBRARY
_N = {}
def names(sw='50GPHJ'):
    if sw not in _N:
        import catalog
        _N[sw] = {}
        p = catalog.X(sw) + '_PID_RAM.csv'
        if os.path.exists(p):
            ac = 3                              # address column (the 50WRHJ-H10 table has a Jump column first)
            for r in csv.reader(open(p, encoding='utf8', errors='ignore')):
                if r and r[0] == 'PID' and 'Address' in r: ac = r.index('Address'); continue
                if len(r) > ac and r[1].startswith('SFP') and r[ac].startswith('0x'): _N[sw][int(r[ac], 16)] = (r[1], r[2])
        # The fault-path words sit in one block; an entry far outside it is a PID-table slip
        # (40LRHJ SFPSF2T at 0x301042, real-car value 0x8000, block at 0x3038xx-0x3039xx).
        if _N[sw]:
            med = sorted(_N[sw])[len(_N[sw]) // 2]
            _N[sw] = {a: v for a, v in _N[sw].items() if abs(a - med) < 0x400}
        # Whole fault-path block from the flash (DFPM base + Volvo DTC table, obdgen.py): the
        # 2003-04 PID tables name only ~108 of 179-189 paths (no SFPFP1P / 2P ...). Keeps the
        # table names, labels the rest 'SFP#idx' with their D2 code(s).
        try:
            import obdgen, catalog
            _N[sw] = obdgen.sfp_map(open(catalog.B(sw), 'rb').read(), _N[sw]) or _N[sw]
        except Exception:
            pass
    return _N[sw]
def active(car, sw='50GPHJ'):
    return {n: (R(car.e, a), d) for a, (n, d) in sorted(names(sw).items()) if R(car.e, a)}


def stored(car, sw='50GPHJ'):
    """Fault paths with a fault stored: status bit 12 (0x1000) set. 0x2002 = tested, no fault;
    words without bit 12 (0x0100, 0x0140, 0x0840, 0x2101 ...) are tests not finished yet or
    pending, which Antler shows as "not present, test not completed" (40LRHJ coolant read 0x0840
    then, 0x3843 once the code was stored)."""
    return {n: v for n, v in active(car, sw).items() if v[0] & 0x1000}
