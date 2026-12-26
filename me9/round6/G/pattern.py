"""Find the FBZFRAT->KFRAT call shape (8-bit lookup, slwi 8, clrlwi, lis/addi r3 record, lhz r4, bl, addi r4,rN, bl)
in every image, by masked instruction pattern (registers of the saved factor free)."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G
def W(f, pc): return struct.unpack_from('>I', f, pc)[0]
for T in ['FOCUS'] + G.VOLVO:
    I = G.imgs()[T]; f = I.f
    for pc in range(0x100000, 0x1C0000, 4):
        if W(f, pc) != 0x5463402E: continue                    # slwi r3,r3,8 (rlwinm r3,r3,8,0,23)
        w1 = W(f, pc + 4)
        if w1 >> 26 != 21 or (w1 >> 21) & 31 != 3: continue     # rlwinm rX,r3,...
        if W(f, pc + 8) >> 16 != 0x3C60: continue               # lis r3
        if W(f, pc + 12) >> 16 != 0x3863: continue              # addi r3,r3
        if W(f, pc + 20) >> 26 != 18: continue
        a = I.sites.get(pc + 12); b = I.sites.get(pc - 16) or I.sites.get(pc - 20)
        print(T, '%X' % (pc + 12), 'record %X' % a if a else '?', 'prev %X' % b if b else '', f[a:a + 22].hex() if a else '')
