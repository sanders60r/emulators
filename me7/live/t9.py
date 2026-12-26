exec(open('t4.py').read().split('for nm, path')[0])
# header OK but cells zero / partial load: what v2 does NOT catch
for nm, blk in (('header only, cells 0', stock[:68] + bytes(512)), ('header 0x0010 only word1', b'\x10\x00' + bytes(578))):
    _, e = boot(LIVE); load(e, blk); e.cpu.phys_write16(FLAG, 0xA55A)
    lg = go(e, pts=PTS[::4]); print(nm, sorted({r for x, y, r, *_ in lg})[:5], e.srst_reasons())
