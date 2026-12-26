"""Print, for XDF objects, the library calls whose argument block points into the object:
    python explore.py XDF PROG NAME[,NAME..]"""
import sys, os
sys.path.insert(0, r'D:\Foundation\emulators\me9'); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck, sites, enginerun

R2, R13 = 0x5CB1F0, 0x7FFFF0


def objects(xdf, names):
    out = {}
    for name, title, kind, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, xdf)):
        if names is None or name in names: out.setdefault(name, info)
    return out


def find_sites(flash, info, slack=4):
    rng = [(p['addr'] - slack, p['addr'] + p['n'] * p['bits'] // 8) for p in info.values()]
    res = []
    for c, d in sites.calls(flash, R2).items():
        R, loads = sites.block_regs(flash, d['start'], c, R2, R13)
        hit = {}
        for r, v in R.items():
            a = sites.cal(v)
            if a is None or r in (2, 13): continue
            for k, p in info.items():
                if p['addr'] - slack <= a < p['addr'] + p['n'] * p['bits'] // 8: hit[r] = (k, a)
        if hit: res.append((c, d, R, loads, hit))
    return res


if __name__ == '__main__':
    xdf, prog, names = sys.argv[1], sys.argv[2], sys.argv[3].split(',')
    flash = open(dict(enginerun.programs())[prog], 'rb').read()
    for name, info in objects(xdf, set(names)).items():
        print(name, {k: '%X/%d/%d%s' % (p['addr'], p['n'], p['bits'], 's' if p['signed'] else 'u') for k, p in info.items()})
        for c, d, R, loads, hit in find_sites(flash, info):
            print('  call %X -> %X  block %X  hit %s' % (c, d['target'], d['start'], {r: '%s:%X' % h for r, h in hit.items()}))
            print('     regs', ' '.join('r%d=%X' % kv for kv in sorted(R.items()) if kv[0] not in (2, 13)))
            print('     loads', ' '.join('%X:%s r%s %s' % (pc, m, rd, ('%X' % ea) if ea is not None else '?') for pc, m, rd, ea in loads))
