"""Round 6 / E: KLPRDKVSFL / KLPRDKVSOH / KLPRDKVSOL layout from the ECU code.

prove_klprd.py PROG XDF --json OUT
For each object (current XDF x address):
  static : record header in the image, every code site that builds the record address, the
           routine it calls (compared instruction by instruction with P010E500 0x10DDE8 + its
           interpolator 0x10CF14), the argument registers r4 (axis 0) / r5 (axis 1) and their
           source (RAM channel, or a RAM variable followed back to its writers).
  bench  : the ECU's own routine run on the booted bench (rb.Bench, no overrides) with a
           synthetic record in scratch RAM: the real x / y breakpoints and 16 distinct values;
           at every grid point the result must be value[ix*ny+iy] (x-major = TunerPro column
           major with x = columns). One midpoint per axis checks the interpolation direction.
           The real flash record is also called at its own grid points.
Read-only: nothing in the image or any XDF is changed."""
import os, sys, json, struct, argparse, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
sys.path.insert(0, r'D:\Foundation\emulators\me9\round5\B')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xdfcheck
from edis import img, P
from sites import find as find_sites

R13 = 0x7FFFF0
NAMES = ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL')
CHAN = r'D:\Foundation\emulators\me9\out\channel_scaling_2026-12-17.csv'
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)


def sx(v): return v - 0x10000 if v & 0x8000 else v


def channels(prog):
    import csv
    out = {}
    for r in csv.DictReader(open(CHAN)):
        if r['program'] == prog and r['verdict'] == 'proven': out[int(r['address'], 16)] = (r['name'], r['file_conv'])
    return out


def norm(f, a, n):
    """instruction list with branch targets made relative (for routine comparison)"""
    out = []
    for i in md.disasm(f[a:a + 4 * n], a):
        o = i.op_str
        if i.mnemonic == 'bl':
            o = 'CALL'                       # callee compared separately
        elif i.mnemonic.startswith('b') and '0x' in o:
            parts = o.split(', ')
            parts[-1] = 'rel%+d' % (int(parts[-1], 16) - i.address)
            o = ', '.join(parts)
        out.append((i.mnemonic, o))
        if i.mnemonic == 'blr': break
    return out


def bl_target(f, a):
    w = int.from_bytes(f[a:a + 4], 'big')
    return a + (((w & 0x3FFFFFC) ^ 0x2000000) - 0x2000000) if w >> 26 == 18 and w & 1 else None


def call_block(f, site):
    """from the addi that builds r3 to the bl: (bl address, target, {reg: insn})"""
    regs = {}
    for i in md.disasm(f[site:site + 4 * 12], site):
        ops = i.op_str.replace(' ', '').split(',')
        if i.mnemonic == 'bl': return i.address, int(ops[0], 16), regs
        if ops and ops[0] in ('r4', 'r5'): regs[ops[0]] = (i.address, i.mnemonic, i.op_str)
    return None, None, regs


def back_reg(f, at, reg, depth=40):
    """last instruction before `at` that writes `reg` (straight-line view)"""
    for a in range(at - 4, at - 4 * depth, -4):
        i = next(md.disasm(f[a:a + 4], a), None)
        if not i: continue
        ops = i.op_str.replace(' ', '').split(',')
        if i.mnemonic in ('sth', 'stb', 'stw', 'cmpwi', 'cmpw', 'cmplwi', 'b', 'beq', 'bne', 'bge', 'ble', 'bgt', 'blt'):
            continue
        if ops and ops[0] == reg: return i
    return None


def writers(f, ram):
    d = (ram - R13) & 0xFFFF
    if sx(d) + R13 != ram: return []
    out = []
    for a in range(0x10000, 0x1C0000, 4):
        w = int.from_bytes(f[a:a + 4], 'big')
        if w >> 26 == 44 and (w >> 16) & 31 == 13 and w & 0xFFFF == d: out.append(a)
    return out


def src_of(f, ch, ins_at, mn, op):
    """describe where an argument register comes from"""
    ops = op.replace(' ', '').split(',')
    if mn in ('lhz', 'lha', 'lbz') and ops[1].endswith('(r13)'):
        ram = (R13 + int(ops[1].split('(')[0], 0)) & 0xFFFFFFFF
        return ram, '%s %X%s' % (mn, ram, (' = ' + ch[ram][0] + ' (' + ch[ram][1] + ')') if ram in ch else '')
    if mn == 'addi' and ops[2] == '0':          # register copy: follow it back
        r = ops[1]
        prev = back_reg(f, ins_at, r)
        # the register was stored to RAM just before: find that store
        for a in range(ins_at - 4, ins_at - 4 * 40, -4):
            i = next(md.disasm(f[a:a + 4], a), None)
            if i and i.mnemonic == 'sth' and i.op_str.replace(' ', '').startswith(r + ',') and i.op_str.endswith('(r13)'):
                ram = (R13 + int(i.op_str.split(',')[1].strip().split('(')[0], 0)) & 0xFFFFFFFF
                return ram, '%s copied (%s at %X stores it to %X)' % (r, 'sth', a, ram)
        return None, '%s copied, last write %s' % (r, prev and '%X %s %s' % (prev.address, prev.mnemonic, prev.op_str))
    return None, '%s %s' % (mn, op)


def var_origin(f, ch, ram):
    """writers of a RAM variable and the channel loads in the 30 instructions before each"""
    res = []
    for w in writers(f, ram):
        loads = []
        for a in range(w - 4, w - 4 * 30, -4):
            i = next(md.disasm(f[a:a + 4], a), None)
            if i and i.mnemonic in ('lhz', 'lha') and i.op_str.endswith('(r13)'):
                r = (R13 + int(i.op_str.split(',')[1].strip().split('(')[0], 0)) & 0xFFFFFFFF
                if r in ch: loads.append('%X:%s %s' % (a, i.mnemonic, ch[r][0]))
        res.append('sth@%X <- %s' % (w, ', '.join(loads) or 'no channel load'))
    return res


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('prog'); ap.add_argument('xdf'); ap.add_argument('--json'); ap.add_argument('--nobench', action='store_true')
    a = ap.parse_args()
    f = img(a.prog); ref = img('P010E500'); ch = channels(a.prog)
    ref_rt, ref_ip = norm(ref, 0x10DDE8, 120), norm(ref, 0x10CF14, 40)
    objs = {n: info for n, t, k, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, a.xdf)) if n in NAMES and k == 'XDFTABLE'}
    out = {}
    bench = None
    for name, info in sorted(objs.items()):
        rec = info['x']['addr'] - 4
        nx, ny = struct.unpack_from('>HH', f, rec)
        r = dict(rec=rec, nx=nx, ny=ny, sites=[])
        if (nx, ny) != (4, 4):
            r['note'] = 'header is not u16 4,4: not the inline-record map'; out[name] = r; continue
        r['x'] = list(struct.unpack_from('>4H', f, rec + 4)); r['y'] = list(struct.unpack_from('>4H', f, rec + 12))
        r['v'] = list(struct.unpack_from('>16H', f, rec + 20))
        r['next_hdr'] = list(struct.unpack_from('>HH', f, rec + 52))
        for site, val in find_sites(f, rec):
            bla, tgt, regs = call_block(f, site)
            if tgt is None: continue
            s = dict(site=site, bl=bla, target=tgt)
            rt = norm(f, tgt, 120)
            ipa = [bl_target(f, x) for x in range(tgt, tgt + 4 * len(rt), 4) if bl_target(f, x)]
            s['same_routine_as_E500_10DDE8'] = rt == ref_rt
            s['interp'] = ipa[0] if ipa else None
            s['same_interp_as_E500_10CF14'] = bool(ipa) and norm(f, ipa[0], 40) == ref_ip
            for reg in ('r4', 'r5'):
                if reg in regs:
                    ram, desc = src_of(f, ch, *regs[reg])
                    s[reg] = desc
                    if ram is not None and ram not in ch: s[reg + '_var'] = var_origin(f, ch, ram)
            r['sites'].append(s)
        out[name] = r
    if not a.nobench:
        import rb
        B = rb.Bench(a.prog)
        for name, r in out.items():
            for s in r.get('sites', []):
                X, Y = r['x'], r['y']; V = [1000 + 37 * k for k in range(16)]
                rec = struct.pack('>HH', 4, 4) + struct.pack('>4H', *X) + struct.pack('>4H', *Y) + struct.pack('>16H', *V)
                B.wbytes(rb.SCRATCH, rec)
                ok = 0; bad = []
                for i in range(4):
                    for j in range(4):
                        res = B.call(s['target'], {3: rb.SCRATCH, 4: X[i], 5: Y[j]})['r'][3] & 0xFFFF
                        if res == V[i * 4 + j]: ok += 1
                        else: bad.append((i, j, res, V[i * 4 + j]))
                # midpoints: along axis 0 between X[1], X[2] at Y[0]; along axis 1 between Y[1], Y[2] at X[0]
                mx = B.call(s['target'], {3: rb.SCRATCH, 4: (X[1] + X[2]) // 2, 5: Y[0]})['r'][3] & 0xFFFF
                my = B.call(s['target'], {3: rb.SCRATCH, 4: X[0], 5: (Y[1] + Y[2]) // 2})['r'][3] & 0xFFFF
                real = [B.call(s['target'], {3: 0x400000 + r['rec'], 4: X[i], 5: Y[j]})['r'][3] & 0xFFFF for i in range(4) for j in range(4)]
                s['bench'] = dict(grid_ok=ok, grid_bad=bad, mid_axis0=(mx, (V[4] + V[8]) / 2), mid_axis1=(my, (V[1] + V[2]) / 2),
                                  real_record_grid=real, real_values=r['v'])
    js = json.dumps(out, indent=1, default=lambda o: o)
    if a.json: open(a.json, 'w').write(js)
    print(js)


if __name__ == '__main__':
    main()
