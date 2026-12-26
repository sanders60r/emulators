"""For a Focus code range, match every calibration site into T (accepted+mutual) and show the T pc / address.
    python near.py PROG FSTART FEND"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G
T = sys.argv[1]; s, e = int(sys.argv[2], 16), int(sys.argv[3], 16)
F = G.imgs()['FOCUS']; Ti = G.imgs()[T]
for pc in range(s, e, 4):
    if pc in F.sites:
        m, why = G.match(F, pc, Ti)
        b = G.RS.best(F, pc, Ti)
        print('%X %X %-14s -> %s' % (pc, F.sites[pc], G.a2l_name(F.sites[pc]), ('T %X forms %X ctx %d/%d' % (m[0], Ti.sites[m[0]], m[1], m[2])) if m else why))
