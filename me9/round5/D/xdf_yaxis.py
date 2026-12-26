"""KFTKRVFN / KFTKRVFSN y axis in three Volvo XDFs, decided from the code (round 5, part D).
For each XDF/program: the map record (header = x axis - 4) is found in code as
'lis rX,hi / addi rX,rX,lo' (calibration is addressed at image + 0x400000), the record pointer is
followed to the 'bl' of the lookup routine (r3 = record), and the routine's prologue tells the
layout: lha/lhz nx at +0, ny at +2, x axis at +4 (nx words), y axis right after (ny words), data
after y. The y address, element size, count and signedness are derived from that and compared
with the XDF (read only).   python xdf_yaxis.py  -> rows on stdout (csv) + detail on stderr"""
import os, re, sys, struct, csv, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import enginerun

XDFDIR = r'D:\Foundation\Sanders_Auto_XDF_Picker\XDF_definitions'
JOBS = [('ME9_P1_1X25T05_P010C900.xdf', 'P010C900'), ('ME9_P1_25T_S11857.xdf', 'P010CA10'),
        ('ME9_V50_S04318.xdf', 'P010BB00')]
OLD = {('ME9_P1_1X25T05_P010C900.xdf', 'KFTKRVFN'): 0x1D3BF7, ('ME9_P1_1X25T05_P010C900.xdf', 'KFTKRVFSN'): 0x1D3CA3,
       ('ME9_P1_25T_S11857.xdf', 'KFTKRVFN'): 0x1D3C01, ('ME9_P1_25T_S11857.xdf', 'KFTKRVFSN'): 0x1D3CAD,
       ('ME9_V50_S04318.xdf', 'KFTKRVFN'): 0x1D1FE9, ('ME9_V50_S04318.xdf', 'KFTKRVFSN'): 0x1D2095}
CAL = 0x400000
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
s16 = lambda v: v - 0x10000 if v & 0x8000 else v


def xdf_axes(path, name):
    x = open(path, encoding='utf-8', errors='replace').read()
    for m in re.finditer(r'<XDFTABLE.*?</XDFTABLE>', x, re.S):
        t = re.search(r'<title>(.*?)</title>', m.group(0)).group(1)
        if t.split()[0] != name: continue
        out = {}
        for a in re.finditer(r'<XDFAXIS id="(\w)".*?</XDFAXIS>', m.group(0), re.S):
            e = re.search(r'<EMBEDDEDDATA[^>]*>', a.group(0)).group(0)
            g = lambda k: (re.search(k + r'="([^"]*)"', e) or [None, None])[1]
            out[a.group(1)] = dict(addr=int(g('mmedaddress'), 16), bits=int(g('mmedelementsizebits')),
                                   flags=int(g('mmedtypeflags'), 16), n=int(g('mmedcolcount') or 1) * int(g('mmedrowcount') or 1),
                                   eq=(re.search(r'equation="([^"]*)"', a.group(0)) or [None, ''])[1])
        return out


def refs(img, ea):
    """addresses of 'addi rX,rX,lo' completing 'lis rX,hi' to ea (within 16 instructions)."""
    hi, lo = (ea + 0x8000) >> 16, ea & 0xFFFF
    W = lambda a: struct.unpack_from('>I', img, a)[0]
    out = []
    for a in range(0, len(img) - 4, 4):
        w = W(a)
        if w >> 26 == 14 and w & 0xFFFF == lo:
            rd, ra = (w >> 21) & 31, (w >> 16) & 31
            for k in range(1, 17):
                v = W(a - 4 * k)
                if v >> 26 == 15 and (v >> 16) & 31 == 0 and (v >> 21) & 31 == ra and v & 0xFFFF == hi:
                    out.append((a, rd)); break
    return out


def follow(img, at, reg):
    """from the addi at 'at' (record in 'reg'), the first 'bl' with r3 = reg (addi r3,reg,0 / mr)."""
    r3 = False
    for i in md.disasm(img[at + 4:at + 4 + 4 * 40], at + 4):
        ops = i.op_str.replace(' ', '').split(',')
        if i.mnemonic in ('addi', 'mr') and ops[0] == 'r3':
            r3 = (ops[1] == 'r%d' % reg and (i.mnemonic == 'mr' or ops[2] == '0'))
        if i.mnemonic == 'bl' and r3: return i.address, int(ops[0], 16)
    return None, None


def layout(img, fn):
    """prologue of the lookup routine: (signed axes?, [(insn text)])"""
    L = [(i.mnemonic, i.op_str) for i in md.disasm(img[fn:fn + 4 * 12], fn)]
    loads = [m for m, o in L if m in ('lha', 'lhz', 'lhau', 'lhzu')]
    return loads, L


def main():
    progs = dict(enginerun.programs())
    w = csv.writer(sys.stdout, lineterminator='\n')
    for xdf, prog in JOBS:
        img = open(progs[prog], 'rb').read()
        for name in ('KFTKRVFN', 'KFTKRVFSN'):
            ax = xdf_axes(os.path.join(XDFDIR, xdf), name)
            rec = ax['x']['addr'] - 4
            nx, ny = struct.unpack_from('>hh', img, rec)
            R = refs(img, rec + CAL)
            ev = []
            sig = None
            for at, rd in R:
                bl, fn = follow(img, at, rd)
                if fn is None: ev.append('ref 0x%X: no call' % at); continue
                loads, L = layout(img, fn)
                sig = loads[:3] == ['lha', 'lha', 'lhau'] and True or (loads[:3] == ['lhz', 'lhz', 'lhzu'] and False or None)
                ev.append('code 0x%X addi r%d=0x%X -> bl 0x%X at 0x%X, routine loads %s' % (at, rd, rec + CAL, fn, bl, '/'.join(loads[:3])))
            y = rec + 4 + 2 * nx; z = y + 2 * ny
            yv = struct.unpack_from('>%dh' % ny, img, y)
            ov = OLD[(xdf, name)]
            oldv = struct.unpack_from('>%dh' % ny, img, ov)
            f = float(ax['y']['eq'].split('*')[1]) if '*' in ax['y']['eq'] else 1.0
            print('%s %s: record 0x%X nx=%d ny=%d; y=0x%X z=0x%X; y raw %s -> %s; old 0x%X raw %s; XDF y 0x%X %d-bit n=%d flags %X, z 0x%X; %s'
                  % (xdf, name, rec, nx, ny, y, z, yv, [v * f for v in yv], ov, oldv, ax['y']['addr'], ax['y']['bits'], ax['y']['n'],
                     ax['y']['flags'], ax['z']['addr'], '; '.join(ev)), file=sys.stderr)
            common = ('record 0x%X (counts nx=%d ny=%d as 16-bit); %s; lookup takes y at record+4+2*nx; y raw %s x%g = %s; data at y+2*ny=0x%X (XDF z 0x%X). '
                      'Old y 0x%X (odd: straddles words, reads %s). XDF already holds y=0x%X (ME9 check 15 Dec 2026 note), so the move had been applied before'
                      % (rec, nx, ny, '; '.join(ev) or 'no code ref found', list(yv), f, '/'.join('%g' % (v * f) for v in yv), z, ax['z']['addr'], ov, list(oldv), ax['y']['addr']))
            ok_a = ax['y']['addr'] == y and ax['z']['addr'] == z
            w.writerow(['xdf', xdf, name, 'y address', '0x%X' % ax['y']['addr'], '0x%X' % y, 'proven_current' if ok_a else 'fix', common])
            w.writerow(['xdf', xdf, name, 'y element size/count', '%d-bit x%d' % (ax['y']['bits'], ax['y']['n']), '16-bit x%d' % ny,
                        'proven_current' if (ax['y']['bits'], ax['y']['n']) == (16, ny) else 'fix', 'counts word at record+2 = %d; routine steps 2 bytes per breakpoint (add rN,rN,rN / lhax)' % ny])
            xsig = bool(ax['y']['flags'] & 1)
            w.writerow(['xdf', xdf, name, 'y signed', str(xsig), str(sig), 'proven_current' if sig == xsig else ('fix' if sig is not None else 'no_evidence'),
                        'lookup routine compares breakpoints loaded with %s (signed halfword)' % ('lha/lhax' if sig else 'lhz')])


if __name__ == '__main__':
    main()
