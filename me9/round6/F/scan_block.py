"""Round 6 F: brute-force search of a reference code block in another image (masked words of
resolve.mask, every alignment, not only calibration sites): best alignments by number of equal
words in the window.   python scan_block.py REF START END TARGET [TARGET ...]"""
import sys, os, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codeid as C
R = C.IM[sys.argv[1]]; s, e = int(sys.argv[2], 16) // 4, int(sys.argv[3], 16) // 4
pat = R.M[s:e]; L = len(pat)
for tk in sys.argv[4:]:
    T = C.IM[tk]; M = T.M; n = len(M)
    # candidate alignments from rare words
    cnt = collections.Counter(M)
    idx = collections.defaultdict(list)
    for i, w in enumerate(M): idx[w].append(i)
    order = sorted(range(L), key=lambda k: cnt[pat[k]])[:6]
    cands = set()
    for k in order:
        for i in idx[pat[k]][:5000]: cands.add(i - k)
    sc = sorted(((sum(1 for k in range(L) if 0 <= a + k < n and M[a + k] == pat[k]), a) for a in cands), reverse=True)[:4]
    for v, a in sc:
        cal = ' '.join('%X:%X' % (4 * (a + k), T.sites[4 * (a + k)]) for k in range(L) if 4 * (a + k) in T.sites)
        print(tk, 'at %X score %d/%d' % (4 * a, v, L), 'cal', cal)
