"""Round 6 G: place objects in each Volvo program by matched code (round 5 C rules), two tiers.

Tier F (Focus RS, A2L-backed): every Focus site whose formed address belongs to the object
  (focus.a2l name at that address is the object, or the address is an XDF part address, or the
  byte before an axis part that is itself an A2L AXIS_PTS start = its count byte) is matched into T
  (resolve.best/accept: >=10 words leading by >=3, or >=7 with no rival at the same routine offset;
  and mutual). T part address = T formed + (Focus part - Focus formed).
Tier D (Volvo donors proven in tier F): programs whose placement of this object tier F proved
  (every part, one address) give their sites the same way, for targets that tier F leaves without
  votes. Donor relative part offsets must equal the Focus ones.
Reverse: T sites forming the current XDF parts (and up to 4 bytes below the lowest) matched back
  into Focus RS, named by focus.a2l.
    python place.py OBJ[,OBJ] [PROGS]      prints votes; used by write_g.py"""
import os, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmatch as G

def legit_focus(O):
    """[(part, Focus formed address h, Focus part address)]. Parts inside the object's own A2L record
    take every site forming an address of that record (the A2L name at h is O); a part outside it
    (a shared axis, its own AXIS_PTS) takes sites forming its address or its count byte just below."""
    by, bn, keys = G.a2l(); fo = G.objs('FOCUS')[O]; out = []
    own = lambda h: G.a2l_name(h).split('+')[0] == O
    lo = min([v['addr'] for v in fo.values()] + ([bn[O]] if O in bn else []))
    H = [h for h in range(lo - 4, max(v['addr'] for v in fo.values()) + 1) if own(h)]
    for k, v in fo.items():
        if own(v['addr']):
            out += [(k, h, v['addr']) for h in H]
        else:
            out += [(k, h, v['addr']) for h in (v['addr'] - 1, v['addr']) if h in by or h == v['addr']]
    return out

def votes_from(R, Rsites, T):
    """Rsites: [(part, R formed h, R part addr)] -> {part: {T addr: [ev]}}, weak list"""
    I = G.imgs(); Ri, Ti = I[R], I[T]; V = collections.defaultdict(lambda: collections.defaultdict(list)); weak = []
    for k, h, pa_ in Rsites:
        for pc in Ri.by.get(h, []):
            m, why = G.match(Ri, pc, Ti)
            if m:
                ta = Ti.sites[m[0]] + (pa_ - h)
                V[k][ta].append('%s %X[%s]->%X[%s] ctx %d/%d' % (R.replace('P010', ''), pc, G.ent(Ri, pc), m[0], G.ent(Ti, m[0]), m[1], m[2]))
            else: weak.append('%s %X(%s)' % (R.replace('P010', ''), pc, why))
    return V, weak

def rsites(O, R, place):
    """Donor R's legit sites, shifted from the Focus ones by the donor's placement."""
    fo = G.objs('FOCUS')[O]
    return [(k, place[k] + (h - fa), place[k]) for k, h, fa in legit_focus(O) if k in place]

def tier_f(O, progs=G.VOLVO):
    res = {}
    for T in progs:
        V, weak = votes_from('FOCUS', legit_focus(O), T); res[T] = (V, weak)
    return res

def single(V):
    """{part: addr} when every part has exactly one voted address."""
    out = {}
    for k, d in V.items():
        if len(d) != 1: return None
        out[k] = list(d)[0]
    return out

def analyse(O, progs=G.VOLVO):
    fo = G.objs('FOCUS')[O]
    F = tier_f(O, G.VOLVO)
    donors = {}
    for T, (V, w) in F.items():
        s = single(V)
        if s and set(s) == set(fo) and all(s[k] - s['z'] == fo[k]['addr'] - fo['z']['addr'] for k in s if 'z' in s) is not None:
            donors[T] = s
    out = {}
    for T in progs:
        V0, weak = F[T]; tier = {k: 'F' for k in V0}
        V = collections.defaultdict(lambda: collections.defaultdict(list))
        for k, d in V0.items(): V[k] = d
        missing = [k for k in fo if k not in V0]
        if missing:
            weak = list(weak)
            for R, pl in donors.items():
                if R == T: continue
                v2, w2 = votes_from(R, [x for x in rsites(O, R, pl) if x[0] in missing], T); weak += w2
                for k, d in v2.items():
                    for a, ev in d.items(): V[k][a] += ev; tier[k] = 'D'
        V = {k: d for k, d in V.items() if d}
        rev = G.reverse(O, T) if G.objs(T).get(O) else []
        out[T] = dict(tier=tier, votes=V, weak=weak, rev=rev, donors=sorted(donors))
    return out

def show(O, progs=G.VOLVO):
    fo = G.objs('FOCUS')[O]
    print('#', O, 'focus', ' '.join('%s=%X' % (k, v['addr']) for k, v in sorted(fo.items())), 'legit', ' '.join('%s:%X' % (k, h) for k, h, a in legit_focus(O)))
    A = analyse(O, progs)
    for T, r in A.items():
        cur = G.objs(T).get(O)
        print('==', T, 'cur', ' '.join('%s=%X' % (k, v['addr']) for k, v in sorted(cur.items())) if cur else '-', 'tier', r['tier'], 'donors', ','.join(r['donors']))
        for k, d in sorted(r['votes'].items()):
            for a, ev in d.items(): print('   %s=%X [%s] %d votes: %s' % (k, a, r['tier'].get(k), len(ev), '; '.join(ev[:3])))
        if not r['votes']: print('   no accepted match; weak', ' '.join(r['weak'][:6]))
        for a, pt, x in r['rev']:
            if isinstance(x, tuple): print('   rev T %X forms %X -> Focus %X ctx %d/%d is %s' % (pt, a, x[1], x[2], x[3], x[0]))
    return A

if __name__ == '__main__':
    progs = sys.argv[2].split(',') if len(sys.argv) > 2 else G.VOLVO
    for O in sys.argv[1].split(','): show(O, progs)
