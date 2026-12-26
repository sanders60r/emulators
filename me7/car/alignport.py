"""Second porting method: a code alignment between two softwares, grown from anchors.

The byte-window match (addrport.Porter) fails where the code around a variable changed between
builds. Here the two codes are aligned as a whole, starting from the variables named in both PID
tables (hundreds), and the alignment is grown in rounds:
  1. anchor pairs (variables known in both softwares) give candidate offsets d = target position
     - reference position for every place the anchor is used;
  2. a reference place keeps the offset that its neighbours (within +-SPAN bytes) agree on, within
     +-SLOP bytes: these are alignment points (reference position, offset);
  3. every RAM / internal-RAM word operand in the reference code is mapped through the nearest
     alignment point; when the target has the same two bytes in front of it at exactly that spot,
     the target operand is a vote for the variable's address there;
  4. variables with enough agreeing votes become new anchors, and the alignment is built again.
    AL = Align(ref, tgt, pairs); AL.grow(); AL.map[ref_address] -> target address
"""
import collections
np = None     # numpy, imported by Align (only when a software is ported)

SPAN, SLOP, MIN_SUP = 96, 6, 3


def _enc(a):
    if 0x300000 <= a < 0x304000: return 0x8000 | (a - 0x300000)
    if 0xF000 <= a < 0xFE00: return a
    return None


def _dec(v):
    if 0x8000 <= v < 0xC000: return 0x300000 + (v & 0x3FFF)
    if 0xF000 <= v < 0xFE00: return v
    return None


def _code_mask(n16):
    m = np.zeros(n16, bool); m[0x8000 // 2:0x10000 // 2] = True; m[0x30000 // 2:] = True
    return m


class Align:
    def __init__(self, ref, tgt, pairs):
        global np
        if np is None:
            import numpy as np
        self.r, self.t = ref, tgt
        self.r16 = np.frombuffer(ref[:len(ref) & ~1], dtype='<u2')
        self.t16 = np.frombuffer(tgt[:len(tgt) & ~1], dtype='<u2')
        self.rc, self.tc = _code_mask(len(self.r16)), _code_mask(len(self.t16))
        self.map = {}
        for ra, ta in pairs:
            if _enc(ra) is not None and _enc(ta) is not None: self.map[ra] = ta
        self.fixed = set(self.map)            # from the PID tables: never overridden
        # every candidate operand site in the reference code
        v = self.r16
        cand = self.rc & (((v >= 0x8000) & (v < 0xC000)) | ((v >= 0xF000) & (v < 0xFE00)))
        cand[:2] = False
        self.sites = np.nonzero(cand)[0] * 2
        self.svals = self.r16[self.sites // 2]
        self._tidx = {}

    def _tpos(self, et):
        p = self._tidx.get(et)
        if p is None:
            p = np.nonzero((self.t16 == et) & self.tc)[0] * 2; self._tidx[et] = p
        return p

    def build(self):
        PR, D = [], []
        for ra, ta in self.map.items():
            er, et = _enc(ra), _enc(ta)
            pr = self.sites[self.svals == er]
            pt = self._tpos(et)
            if len(pr) == 0 or len(pt) == 0 or len(pr) * len(pt) > 20000: continue
            PR.append(np.repeat(pr, len(pt))); D.append(np.tile(pt, len(pr)) - np.repeat(pr, len(pt)))
        if not PR:
            self.ap = self.ad = np.zeros(0, np.int64); return 0
        PR = np.concatenate(PR); D = np.concatenate(D)
        o = np.lexsort((D, PR)); PR, D = PR[o], D[o]
        pts_p, pts_d = [], []
        up = np.unique(PR)
        lo_all = np.searchsorted(PR, up - SPAN); hi_all = np.searchsorted(PR, up + SPAN, side='right')
        for k, p in enumerate(up):
            lo, hi = lo_all[k], hi_all[k]
            nP, nD = PR[lo:hi], D[lo:hi]
            m = nP == p
            oth = np.sort(nD[~m])
            if len(oth) < MIN_SUP: continue
            own = nD[m]
            # support of every own offset in one array call (one call per offset was 36M
            # numpy calls for three ports); the loop below keeps the same tie rules
            S = (np.searchsorted(oth, own + SLOP, side='right') - np.searchsorted(oth, own - SLOP)).tolist()
            best, bd, second = 0, None, 0
            for d, s in zip(own.tolist(), S):
                if s > best: second, best, bd = best, s, d
                elif s > second and abs(d - bd) > SLOP: second = s
            if best >= MIN_SUP and best > second:
                pts_p.append(p); pts_d.append(bd)
        self.ap = np.array(pts_p, np.int64); self.ad = np.array(pts_d, np.int64)
        return len(self.ap)

    def where(self, p):
        """Target position of reference code position p (exact spot), or None."""
        if not len(self.ap): return None
        i = np.searchsorted(self.ap, p)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.ap) and abs(int(self.ap[j]) - p) <= SPAN:
                if best is None or abs(int(self.ap[j]) - p) < abs(int(self.ap[best]) - p): best = j
        if best is None: return None
        return p + int(self.ad[best])

    def vote(self):
        votes = collections.defaultdict(collections.Counter)
        if not len(self.ap): return votes
        i = np.clip(np.searchsorted(self.ap, self.sites), 1, len(self.ap) - 1)
        dl = np.abs(self.sites - self.ap[i - 1]); dr = np.abs(self.ap[i] - self.sites)
        j = np.where(dl <= dr, i - 1, i); dist = np.minimum(dl, dr)
        q = self.sites + self.ad[j]
        ok = (dist <= SPAN) & (q >= 2) & (q < len(self.t) - 2) & (q % 2 == 0)
        r, t = self.r, self.t
        for p, qq in zip(self.sites[ok], q[ok]):
            p, qq = int(p), int(qq)
            if r[p - 2:p] != t[qq - 2:qq]: continue
            ra = _dec(r[p] | r[p + 1] << 8); ta = _dec(t[qq] | t[qq + 1] << 8)
            if ra is None or ta is None: continue
            if (ra >= 0x300000) != (ta >= 0x300000): continue
            votes[ra][ta] += 1
        return votes

    def grow(self, rounds=4, min_votes=2, agree=0.7, log=None):
        for k in range(rounds):
            n = self.build(); votes = self.vote(); added = 0
            for ra, c in votes.items():
                if ra in self.fixed: continue
                ta, nv = c.most_common(1)[0]
                if nv >= min_votes and nv >= agree * sum(c.values()):
                    if self.map.get(ra) != ta: added += 1
                    self.map[ra] = ta
            if log: log('align round %d: %d alignment points, %d variables mapped (+%d)' % (k + 1, n, len(self.map), added))
            if not added: break
        self.votes = votes
        return self.map


def port_bit(AL, a, bit):
    """(word, bit) in the target for bit `bit` of reference word a (0xFD00-0xFDFE): its BSET /
    BCLR / JB / JNB instructions mapped through the alignment, same instruction at the spot."""
    votes = collections.Counter(); off = (a - 0xFD00) // 2; r, t = AL.r, AL.t
    for p in range(0x8000, len(r) - 4, 2):
        if r[p + 1] != off: continue
        op = r[p]
        if (op & 0x0F) in (0x0E, 0x0F) and op >> 4 == bit: jb = False
        elif op in (0x8A, 0x9A, 0xAA, 0xBA) and r[p + 3] >> 4 == bit: jb = True
        else: continue
        q = AL.where(p)
        if q is None or q < 0 or q + 4 > len(t) or q % 2: continue
        if jb and t[q] == op: votes[(0xFD00 + 2 * t[q + 1], t[q + 3] >> 4)] += 1
        elif not jb and (t[q] & 0x0F) == (op & 0x0F): votes[(0xFD00 + 2 * t[q + 1], t[q] >> 4)] += 1
    if not votes: return None, 0, 0
    v, nv = votes.most_common(1)[0]
    return v, nv, sum(votes.values())


def graded(ref, tgt, ref_pid, tgt_pid, hold=0.2, rounds=6, log=None):
    """Alignment built with a share of the shared PID names held back, then graded on them:
    returns (Align, share right of those it found, number found)."""
    import random
    names = sorted(k for k in ref_pid if k in tgt_pid and isinstance(ref_pid[k], int) and isinstance(tgt_pid[k], int)
                   and _enc(ref_pid[k]) is not None and _enc(tgt_pid[k]) is not None)
    rnd = random.Random(7); test = set(rnd.sample(names, int(len(names) * hold))) if names else set()
    pairs = [(ref_pid[k], tgt_pid[k]) for k in names if k not in test]
    AL = Align(ref, tgt, pairs); AL.grow(rounds=rounds, log=log)
    found = [k for k in test if ref_pid[k] in AL.map]
    right = sum(AL.map[ref_pid[k]] == tgt_pid[k] for k in found)
    return AL, (right / len(found) if found else 0.0), len(found)
