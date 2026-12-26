"""PS50F100 block checksums as the program checks them after a warm reset (0xC24C0 / 0xBA0DC):
69 blocks, descriptors (start, end, sum, ~sum) at 0x1FF0, 0x1FFB0, r2-0x990 and 0xA0170; sum of
half-words from start to end. A mismatch asks for reset 0x134 (0xC22A4). Usage: ps50_blocksum.py <bin>"""
import struct, sys
f = open(sys.argv[1], 'rb').read()
r2 = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x5CB1F0
def fo(a): return a - 0x400000 if a >= 0x400000 else a
def ent(i):
    if i == 0: base = 0x1FF0
    elif i < 5: base = 0x1FFB0
    elif i < 11: base = r2 - 0x990
    else: base = 0xA0170
    a = fo(base + 16 * i)
    return a, struct.unpack_from('>4I', f, a)
for i in range(0x45):
    a, (s, e, sm, inv) = ent(i)
    if s > e or (sm + inv) & 0xFFFFFFFF == 0xFFFFFFFF and s == e: pass
    if s > e: continue
    if (sm + inv) & 0xFFFFFFFF != 0xFFFFFFFF: print(i, 'entry', hex(a), 'no stored pair'); continue
    if fo(e) > len(f): print(i, 'outside', hex(s), hex(e)); continue
    c = 0
    for k in range(fo(s), fo(e), 2): c += struct.unpack_from('>H', f, k)[0]
    c &= 0xFFFFFFFF
    print(i, hex(s), hex(e), 'stored', hex(sm), 'calc', hex(c), 'OK' if c == sm else 'BAD')
