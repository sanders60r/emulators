"""Find the KFWKSTAB-style call block (lbz r5,(r2); lbz r3,(r2); lhz r8,(r13); lbz r9,(r13);
addi r4/r6/r7,r2; bl) in an image; resolve r2/r13 addresses (r2 from boot code)."""
import sys, capstone, re
from edis import img
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
def sx(v): return v - 0x10000 if v & 0x8000 else v
def regbase(f, reg):
    """last 'lis reg,H ; addi reg,reg,L' giving a flash/RAM address (>= 0x400000) in code."""
    best = None
    for a in range(0, 0x1C0000, 4):
        w = int.from_bytes(f[a:a+4], 'big')
        if w >> 26 == 15 and (w >> 21) & 31 == reg and (w >> 16) & 31 == 0:
            v = int.from_bytes(f[a+4:a+8], 'big')
            if v >> 26 in (14, 24) and (v >> 21) & 31 == reg and (v >> 16) & 31 == reg:
                val = ((w & 0xFFFF) << 16) + (sx(v & 0xFFFF) if v >> 26 == 14 else v & 0xFFFF)
                if val >= 0x400000: best = val
    return best
PAT = [(34, 5, 2), (34, 3, 2), (40, 8, 13), (34, 9, 13), (14, 4, 2), (14, 6, 2), (14, 7, 2)]
def find(f):
    r2, r13 = regbase(f, 2), regbase(f, 13)
    out = []
    for a in range(0x10000, 0x1C0000, 4):
        ok = True; ea = []
        for k, (op, rd, ra) in enumerate(PAT):
            w = int.from_bytes(f[a+4*k:a+4*k+4], 'big')
            if w >> 26 != op or (w >> 21) & 31 != rd or (w >> 16) & 31 != ra: ok = False; break
            ea.append(((r2 if ra == 2 else r13) + sx(w & 0xFFFF)) & 0xFFFFFFFF)
        if ok:
            bl = int.from_bytes(f[a+28:a+32], 'big')
            tgt = a + 28 + (((bl & 0x3FFFFFC) ^ 0x2000000) - 0x2000000) if bl >> 26 == 18 else None
            out.append(dict(site=a, r2=r2, r13=r13, nx_a=ea[1], ny_a=ea[0], x_in=ea[2], y_in=ea[3], x=ea[4], y=ea[5], z=ea[6], bl=tgt))
    return out
if __name__ == '__main__':
    for p in sys.argv[1:]:
        f = img(p)
        for d in find(f):
            g = lambda a: f[a - 0x400000] if 0x400000 <= a < 0x400000 + len(f) else -1
            nx, ny = g(d["nx_a"]), g(d["ny_a"])
            print(p, ' '.join('%s=%X' % (k, v) for k, v in d.items() if v is not None), 'nx=%d ny=%d' % (nx, ny))
