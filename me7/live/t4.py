import sys
exec(open('t3.py').read().split('# A:')[0])
f = open(LIVE, 'rb').read(); stock = f[TAB:TAB + 580]; xa, ya, c = table(stock); nx, ny = len(xa), len(ya)
def edited(pct):
    ed = bytearray(stock); o = 4 + 2*nx + 2*ny + 2*(6*ny + 9)
    struct.pack_into('<H', ed, o, min(0xFFFF, int(struct.unpack_from('<H', ed, o)[0] * pct))); return bytes(ed)
for nm, path, blk, flag in (('stock bin, +2M', STOCK, None, 0), ('live, unedited', LIVE, stock, 0xA55A),
                            ('live, +10%', LIVE, edited(1.10), 0xA55A), ('live flag off, +10% in RAM', LIVE, edited(1.10), 0)):
    _, e = boot(path); e.run(2_000_000)
    if blk: load(e, blk); e.cpu.phys_write16(FLAG, flag)
    n0 = [0]; where = []
    def chk(e):
        n = e.cpu.L.cpu_srst_count(e.cpu.h)
        if n != n0[0]: where.append(len(lg)); n0[0] = n
    lg = []
    for rpm, maf, tps in PTS:
        e.crank(rpm, cc=(15,), bits=(15,)); e.adc(0, maf); e.adc(1, tps); e.adc(3, 0x3FF - tps)
        k = e.cpu.L.cpu_srst_count(e.cpu.h); cap(e, 1_500_000, lg)
        if e.cpu.L.cpu_srst_count(e.cpu.h) != k: where.append((rpm, maf, tps))
    print(nm, e.srst_reasons(), where)
