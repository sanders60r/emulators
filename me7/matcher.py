"""Behavioural matcher: template channel -> target address.

1. Every RAM byte gets a trajectory over the stimulus phases (z-scored).
2. Region alignment: around each channel, try every shift d in +-MAXD and count
   how many moving bytes in the window line up (correlation > THR) between
   A[p] and B[p+d]. RAM blocks keep their internal order between builds, so the
   best shift for the neighbourhood is the shift for the channel.
3. The channel's own trajectory must also agree at that shift (corr check);
   otherwise fall back to the best-correlated candidate and flag it."""
import numpy as np
from behave import addr_to_idx, idx_to_addr

MAXD, WIN, THR = 0x400, 0x60, 0.98
MINV, STRONGV = 12, 20

def zscore(M):
    X = M.astype(np.float64)
    mu, sd = X.mean(0), X.std(0)
    mov = sd > 0
    Z = np.zeros_like(X); Z[:, mov] = (X[:, mov] - mu[mov]) / sd[mov]
    return Z, mov

def word_series(M, i):
    return M[:, i].astype(np.float64) + M[:, i + 1].astype(np.float64) * 256

def corr(u, v):
    if u.std() == 0 or v.std() == 0: return 0.0
    return float(np.corrcoef(u, v)[0, 1])

AMBIG = 0.005
ANCHOR_WIN = 0x20

def _twin(va, B, j, w, cc):
    """True if a neighbouring word/byte tracks the channel as well as the pick
    (e.g. tevfakge_w and the te copies right after it): the match can't tell
    them apart, so it must not stand on its own."""
    step = 2 if w else 1
    for dd in (-2 * step, -step, step, 2 * step):
        k = j + dd
        if k < 0 or k + 1 >= B.shape[1]: continue
        vb = word_series(B, k) if w else B[:, k].astype(np.float64)
        if corr(va, vb) >= cc - AMBIG: return True
    return False

def _anchor_shift(a, anchors):
    """Shift of the nearest PID anchor within ANCHOR_WIN of template address a."""
    best = None
    for ta, ga in anchors or ():
        if ta == a: continue
        dist = abs(ta - a)
        if dist <= ANCHOR_WIN and (best is None or dist < best[0]): best = (dist, ga - ta)
    return None if best is None else best[1]

def match(A, B, channels, anchors=None):
    n = A.shape[0]
    ZA, movA = zscore(A); ZB, movB = zscore(B)
    N = A.shape[1]
    res = {}
    for name, a, w in channels:
        i = addr_to_idx(a)
        if i is None: continue
        va = word_series(A, i) if w else A[:, i].astype(np.float64)
        if va.std() == 0:
            res[name] = (None, 0.0, 'constant'); continue
        lo, hi = max(0, i - WIN), min(N, i + WIN)
        space_lo, space_hi = (0, 0x10000) if i < 0x10000 else (0x10000, N)
        best = []
        for d in range(-MAXD, MAXD + 1, 1 if not w else 2):
            p0, p1 = max(lo, space_lo - d), min(hi, space_hi - d)
            if p1 <= p0: continue
            sa = ZA[:, p0:p1]; sb = ZB[:, p0 + d:p1 + d]
            m = movA[p0:p1] & movB[p0 + d:p1 + d]
            if not m.any(): continue
            c = (sa[:, m] * sb[:, m]).sum(0) / n
            best.append((int((c > THR).sum()), d))
        best.sort(reverse=True)
        pick = None
        for votes, d in best[:6]:
            j = i + d
            vb = word_series(B, j) if w else B[:, j].astype(np.float64)
            cc = corr(va, vb)
            if cc > 0.9 and votes >= MINV:
                pick = (idx_to_addr(j), cc, 'ambiguous' if _twin(va, B, j, w, cc) else 'aligned'); break
        if pick is None and best and best[0][0] >= STRONGV:
            votes, d = best[0]
            j = i + d
            vb = word_series(B, j) if w else B[:, j].astype(np.float64)
            cc = corr(va, vb)
            if cc > 0.3:
                pick = (idx_to_addr(j), cc, 'aligned-lowcorr')
        if pick is None:
            # fallback: global best correlation
            ZBw = ZB if not w else None
            cands = []
            rng = range(space_lo, space_hi - 1, 2 if w else 1)
            vz = (va - va.mean()) / va.std()
            if w:
                X = B[:, space_lo:space_hi:2].astype(np.float64) + B[:, space_lo + 1:space_hi:2].astype(np.float64) * 256
                sd = X.std(0); ok = sd > 0
                Zx = np.zeros_like(X); Zx[:, ok] = (X[:, ok] - X.mean(0)[ok]) / sd[ok]
                cc = Zx.T @ vz / n; k = int(np.argmax(cc)); j = space_lo + 2 * k
            else:
                cc = ZB[:, space_lo:space_hi].T @ vz / n; k = int(np.argmax(cc)); j = space_lo + k
            pick = (idx_to_addr(j), float(cc[k]), 'unaligned')
        if pick and pick[2] == 'ambiguous':
            sh = _anchor_shift(a, anchors)
            if sh is not None:
                k = addr_to_idx(a + sh)
                if k is not None and k + 1 < B.shape[1]:
                    vb = word_series(B, k) if w else B[:, k].astype(np.float64)
                    c2 = corr(va, vb)
                    if c2 >= pick[1] - AMBIG:
                        pick = (a + sh, c2, 'aligned-anchored')
        res[name] = pick
    return res
