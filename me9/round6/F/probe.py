"""Round 6 F debug: forward votes for an object and reverse identification of given addresses.
    python probe.py PROG NAME [hexaddr ...]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codeid as C

tk, name = sys.argv[1], sys.argv[2]
for p, (v, w) in C.forward(tk, name).items():
    if v or w: print('fwd', p, 'votes:', C.fmt_votes(v), '| weak:', ' '.join('%X<-%s(%d/%d)' % (a, r[0].replace('P010', ''), r[3], r[4]) for a, r in w[:8]))
for i, uid, n, t, kind, info, d in [(i,) + o for i, o in enumerate(C.OBJS[tk]) if o[1] == name]:
    print('instance', uid, ' '.join('%s=%X' % (k, v['addr']) for k, v in info.items()))
    lo = min(v['addr'] for v in info.values()) if len(info) > 1 else None
    for k, v in info.items():
        f, s = C.reverse(tk, v['addr'], lo)
        print('   rev', k, '%X' % v['addr'], 'sites', ' '.join('%X:%s%s' % (pc, a, '+%d' % o if o else '') for pc, a, o in s), '->', {n: sorted(r) for n, r in f.items()})
for a in sys.argv[3:]:
    f, s = C.reverse(tk, int(a, 16))
    print('addr', a, 'sites', ' '.join('%X:%s' % (pc, ac) for pc, ac, o in s), '->', {n: sorted(r) for n, r in f.items()})
