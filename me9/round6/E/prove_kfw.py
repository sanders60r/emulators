"""Round 6 / E: KFWKSTAB x axis in ME9_C30_S27442.xdf (P010G210) and ME9_V50_S04318.xdf (P010BB00).

Static: the only call block that passes the KFWKSTAB record (kfw_sites.find: r3 = nx u8, r5 = ny u8,
r4 = x breakpoints, r6 = y breakpoints, r7 = values, r8 = x input lhz, r9 = y input lbz), the called
routine and its interpolator compared instruction by instruction with the Focus RS code (whose
inputs are A2L-named: tabst_w 0x804144 UWORD t1sxs_uw_q1, tmst 0x8040BD UBYTE temp_ub_q0p75_o48),
the load types inside the routine, the record bytes against the Focus RS record (A2L 0x1C6FEC),
and the reference fingerprint of the x input variable (writers / readers) against tabst_w.
Bench: the ECU's own routine on the booted bench with a synthetic record in scratch RAM (real
breakpoints, 16 distinct values): grid result must be value[ix*ny+iy]. Read-only."""
import os, sys, json, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
sys.path.insert(0, r'D:\Foundation\emulators\me9\round5\B')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from edis import img
from kfw_sites import find
from prove_klprd import norm, bl_target, R13, sx
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
FOCUS_TABST, FOCUS_TMST = 0x804144, 0x8040BD


def refs(f, ram):
    d = (ram - R13) & 0xFFFF; out = []
    for a in range(0x10000, 0x1C0000, 4):
        w = int.from_bytes(f[a:a + 4], 'big')
        if (w >> 26) in (40, 42, 44, 34, 38) and (w >> 16) & 31 == 13 and w & 0xFFFF == d:
            out.append((a, {40: 'lhz', 42: 'lha', 44: 'sth', 34: 'lbz', 38: 'stb'}[w >> 26]))
    return out


def shape(f, a, n=10):
    """mnemonics of the n instructions before a store (displacements dropped)"""
    return [i.mnemonic for i in md.disasm(f[a - 4 * n:a + 4], a - 4 * n)]


def main(prog):
    f, F = img(prog), img('FOCUS')
    (d,), (fd,) = find(f), find(F)
    rec = d['nx_a']; frec = fd['nx_a']
    n = lambda a: a - 0x400000
    r = dict(prog=prog, site=d['site'], bl=d['bl'], rec=n(rec), x=n(d['x']), y=n(d['y']), z=n(d['z']), x_in=d['x_in'], y_in=d['y_in'])
    r['layout'] = dict(nx=f[n(rec)], ny=f[n(rec) + 1], x_rel=d['x'] - rec, y_rel=d['y'] - rec, z_rel=d['z'] - rec)
    r['focus_layout'] = dict(rec=n(frec), x_in=fd['x_in'], y_in=fd['y_in'], x_rel=fd['x'] - frec, y_rel=fd['y'] - frec, z_rel=fd['z'] - frec)
    rt, frt = norm(f, d['bl'], 120), norm(F, fd['bl'], 120)
    r['same_routine_as_focus'] = rt == frt
    ip = [bl_target(f, a) for a in range(d['bl'], d['bl'] + 4 * len(rt), 4) if bl_target(f, a)][0]
    fip = [bl_target(F, a) for a in range(fd['bl'], fd['bl'] + 4 * len(frt), 4) if bl_target(F, a)][0]
    r['interp'] = ip; r['same_interp_as_focus'] = norm(f, ip, 40) == norm(F, fip, 40)
    body = [x for x in rt]
    r['x_load'] = next(m for m, o in body if o.endswith('0(r4)'))
    r['y_load'] = next(m for m, o in body if o.endswith('0(r6)'))
    r['v_load'] = [m for m, o in norm(f, ip, 40) if m.startswith('l')][0]
    lenrec = 2 + 2 * 4 + 4 + 16
    r['record_bytes'] = f[n(rec):n(rec) + lenrec].hex(); r['focus_record_bytes'] = F[n(frec):n(frec) + lenrec].hex()
    r['record_equal_focus'] = r['record_bytes'] == r['focus_record_bytes']
    r['x_breakpoints'] = [int.from_bytes(f[r['x'] + 2 * i:r['x'] + 2 * i + 2], 'big') for i in range(4)]
    r['y_breakpoints'] = list(f[r['y']:r['y'] + 4]); r['values'] = list(f[r['z']:r['z'] + 16])
    # reference fingerprint of the x input against tabst_w
    rx, rf = refs(f, d['x_in']), refs(F, FOCUS_TABST)
    r['x_in_refs'] = '%d stores / %d loads' % (sum(k == 'sth' for a, k in rx), sum(k != 'sth' for a, k in rx))
    r['tabst_w_refs_focus'] = '%d stores / %d loads' % (sum(k == 'sth' for a, k in rf), sum(k != 'sth' for a, k in rf))
    ws, fws = [a for a, k in rx if k == 'sth'], [a for a, k in rf if k == 'sth']
    r['x_in_store_shapes_equal_tabst_w'] = len(ws) == len(fws) and all(shape(f, a) == shape(F, b) for a, b in zip(ws, fws))
    ry, ryf = refs(f, d['y_in']), refs(F, FOCUS_TMST)
    r['y_in_refs'] = '%d stores / %d loads' % (sum(k == 'stb' for a, k in ry), sum(k != 'stb' for a, k in ry))
    r['tmst_refs_focus'] = '%d stores / %d loads' % (sum(k == 'stb' for a, k in ryf), sum(k != 'stb' for a, k in ryf))
    # bench
    import rb
    B = rb.Bench(prog)
    X, Y = r['x_breakpoints'], r['y_breakpoints']; V = [10 + 13 * k for k in range(16)]
    S = rb.SCRATCH
    B.wbytes(S, bytes(sum(([x >> 8, x & 255] for x in X), [])) + bytes(Y) + bytes(V))
    ok, bad = 0, []
    for i in range(4):
        for j in range(4):
            res = B.call(d['bl'], {3: 4, 4: S, 5: 4, 6: S + 8, 7: S + 12, 8: X[i], 9: Y[j]})['r'][3] & 0xFF
            if res == V[i * 4 + j]: ok += 1
            else: bad.append((i, j, res, V[i * 4 + j]))
    mx = B.call(d['bl'], {3: 4, 4: S, 5: 4, 6: S + 8, 7: S + 12, 8: (X[1] + X[2]) // 2, 9: Y[0]})['r'][3] & 0xFF
    real = [B.call(d['bl'], {3: 4, 4: d['x'], 5: 4, 6: d['y'], 7: d['z'], 8: X[i], 9: Y[j]})['r'][3] & 0xFF for i in range(4) for j in range(4)]
    r['bench'] = dict(grid_ok=ok, grid_bad=bad, mid_axis0=(mx, (V[4] + V[8]) / 2), real_grid=real, real_equals_values_colmajor=real == r['values'])
    return r


if __name__ == '__main__':
    # prove_kfw.py OUT.json PROG ...
    out = {p: main(p) for p in sys.argv[2:]}
    js = json.dumps(out, indent=1, default=str)
    open(sys.argv[1], 'w').write(js)
    print(js)
