"""Round 6 / E: the KLPRDKVSFL/OH/OL objects of the curve-family programs (C900, CA10, BB00, V70,
Focus RS). Static: the code site that builds the record (count u8 at x-2), the argument block
(lbz r3 = count, r4 = rec+2 = breakpoints, r5 = rec+10 = values) and the load types of the
called routine (breakpoints lhz / lha, values lbz / lhz) against the XDF's x and z parts.
prove_curve.py -> prints one line per object (used for E.csv evidence). Read-only."""
import os, sys, struct, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck
from edis import img
from sites import find as find_sites
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
NAMES = ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL')
FAM = {'ME9_P1_1X25T05_P010C900.xdf': 'P010C900', 'ME9_P1_25T_S11857.xdf': 'P010CA10',
       'ME9_V50_S04318.xdf': 'P010BB00', 'ME9_V70_S27438.xdf': 'V70', 'ME9_FORD_FOCUS_RS_S34255.xdf': 'FOCUS'}


def check(xdf, prog):
    f = img(prog); res = {}
    for name, t, k, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, xdf)):
        if name not in NAMES or k != 'XDFTABLE': continue
        xa, za = info['x']['addr'], info['z']['addr']; rec = xa - 2
        ev = ['rec %X count u8=%d' % (rec, f[rec])]
        ok = f[rec] == 4 and za == xa + 8
        for site, val in find_sites(f, rec):
            ins = list(md.disasm(f[site:site + 40], site))
            ops = [(i.mnemonic, i.op_str) for i in ins]
            bl = next((i for i in ins if i.mnemonic == 'bl'), None)
            if not bl: continue
            tgt = int(bl.op_str, 16)
            body = list(md.disasm(f[tgt:tgt + 4 * 90], tgt))
            xl = next((i.mnemonic for i in body if i.op_str.endswith('0(r4)')), '?')
            end = next((j for j, i in enumerate(body) if i.mnemonic == 'blr'), len(body))
            vl = next((i.mnemonic for i in body[:end] if i.op_str.replace(' ', '') in ('r5,0(r4)',)), '?')
            args = ' '.join('%s %s;' % o for o in ops[1:ops.index(('bl', bl.op_str))])
            xs = 'signed' if xl == 'lha' else 'unsigned'
            vb = 8 if vl == 'lbz' else 16
            same = (xs == ('signed' if info['x']['signed'] else 'unsigned') and vb == info['z']['bits'] and info['x']['bits'] == 16)
            ok = ok and same
            ev.append('site %X [%s] bl %X: breakpoints %s (%s), values %s (%d bit) -> XDF x %d%s z %d bit at x+8: %s' % (
                site, args.strip(), tgt, xl, xs, vl, vb, info['x']['bits'], 's' if info['x']['signed'] else 'u',
                info['z']['bits'], 'agrees' if same else 'DIFFERS'))
        res[name] = (ok, '; '.join(ev), info)
    return res


if __name__ == '__main__':
    for xdf, prog in FAM.items():
        for n, (ok, ev, info) in check(xdf, prog).items():
            print(xdf, n, ok, ev)
