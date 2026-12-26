"""eemap.py: where a Volvo ME7 build keeps its SPI EEPROM pages in RAM, and rebuild an EEPROM image from a real RAM dump.
   python eemap.py <flash.bin> [ram_dump.bin ...]
Finds the firmware's page table (32 x 16-byte pages; low byte: bit0 = page has a checksum, bit1 = written back at
key-off; high byte = mirror offset / 16) and the RAM mirror base (by booting the emulator with a marked EEPROM and
finding the no-checksum pages), then rebuilds the pages that live in the mirror from each dump."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fastemu

def w(d, a): return d[a] | d[a + 1] << 8

def find_table(f):
    for a in range(0, min(len(f), 0x40000) - 64, 2):
        ws = [w(f, a + 2 * k) for k in range(32)]
        hi = [x >> 8 for x in ws]
        if hi[:4] == [0, 1, 2, 3] and all(0 <= hi[k + 1] - hi[k] <= 1 for k in range(31)) and 0x18 <= hi[-1] <= 0x20 \
           and sum(1 for x in ws if x & 1) >= 10 and sum(1 for x in ws if x & 2) >= 10:
            return a, ws
    return None, None

def mirror_base(f, table):
    n = fastemu._ee_probe(f); size = 1024 if n == 2 else 512
    img = bytearray(size)
    for p in range(size // 16):
        for i in range(16): img[p * 16 + i] = (p * 7 + i * 13 + 0x21) & 0xFF
    e = fastemu.make(f, bytes(img)); e.set_ignore_srst(True); e.adc(5, 716); e.adc(13, 0xC0)
    e.run(30_000_000)
    ram = bytes(e.cpu.extram[:0x10000])
    bases = []
    for p, ent in enumerate(table):
        if ent & 1: continue
        i = ram.find(bytes(img[p * 16:p * 16 + 16]))
        if i >= 0: bases.append(0x300000 + i - (ent >> 8) * 16)
    return (max(set(bases), key=bases.count) if bases else None), n

def rebuild(ram, base, table):
    """-> {page: 16 bytes} for every page whose mirror block is unique to it"""
    out = {}
    for p, ent in enumerate(table):
        o = base - 0x300000 + (ent >> 8) * 16
        out[p] = ram[o:o + 16]
    return out

def checksum_ok(page_bytes, page):
    """checksum pages: bytes 14-15 (LE) = 0xFFFF - (sum of bytes 0-13 + page - 1); 596 of 600 pages in 30 car dumps
    (the 4 misses: page 10 wiped to zero in RAM)"""
    return 0xFFFF - ((sum(page_bytes[:14]) + page - 1) & 0xFFFF) == (page_bytes[14] | page_bytes[15] << 8)

def image_from_dump(f, ram):
    """EEPROM image (512 B, or 1 KB on 2-address-byte builds) from a car RAM dump of this software. Pages 11-13
    share one mirror block (three copies) and are left FF, as on every car seen."""
    ta, table = find_table(f); base, n = mirror_base(f, table)
    img = bytearray(b'\xff' * (1024 if n == 2 else 512))
    for p, pg in rebuild(ram, base, table).items():
        if p not in (11, 12, 13): img[p * 16:p * 16 + 16] = pg
    return bytes(img)

if __name__ == '__main__':
    f = open(sys.argv[1], 'rb').read()
    ta, table = find_table(f)
    print('page table at 0x%X' % ta if ta is not None else 'no page table found')
    if table:
        base, n = mirror_base(f, table)
        print('EEPROM address bytes %d; RAM mirror base %s (%d bytes)' % (n, '0x%06X' % base if base else '?', ((table[-1] >> 8) + 1) * 16))
        print('pages:', ' '.join('%d:%s%s>%02X' % (p, 'C' if e & 1 else '-', 'W' if e & 2 else '-', e >> 8) for p, e in enumerate(table)))
        for r in sys.argv[2:]:
            pages = rebuild(open(r, 'rb').read(), base, table)
            print('==', os.path.basename(r))
            for p in range(32): print('  p%02d %s%s' % (p, pages[p].hex(' '), '  checksum %s' % ('ok' if checksum_ok(pages[p], p) else 'BAD') if table[p] & 1 and p not in (11, 12, 13) else ''))
