"""Log checks for P.md on the real-car S27442 (P010G210) log.
    python logp.py [LOG.csv]
(a) ps_w against rl_w (the model relation rl = fupsrl * (ps - pirg) is linear at fixed speed),
    ps_w against pvdkds_w; (b) WOT: ps_w - pvd_w, ps_w - pvdkds_w; (c) gangi 0 / 7 samples;
(d) lditv_w range (ldimx_w itself is not logged)."""
import csv, sys, collections
import numpy as np
LOG = sys.argv[1] if len(sys.argv) > 1 else r'C:\Users\alex\AppData\Local\Temp\claude\s\426794061514\scratchpad\liveS27442.csv'


def load(p=LOG):
    r = list(csv.reader(open(p, encoding='latin-1')))
    names = [h.split()[-1] if ')' in h else h for h in r[0]]
    names[0] = 't'
    cols = collections.defaultdict(list)
    for row in r[1:]:
        if len(row) != len(names): continue
        try: v = [float(x) for x in row]
        except ValueError: continue
        for n, x in zip(names, v): cols[n].append(x)
    return {n: np.array(v) for n, v in cols.items()}


def pct(x, q): return np.percentile(x, q) if len(x) else float('nan')


def fit(x, y):
    A = np.vstack([x, np.ones_like(x)]).T
    (a, b), res, *_ = np.linalg.lstsq(A, y, rcond=None)
    yy = a * x + b; ss = ((y - y.mean()) ** 2).sum()
    return a, b, 1 - ((y - yy) ** 2).sum() / ss if ss else float('nan'), np.abs(y - yy).max()


def main():
    L = load(); n = len(L['t'])
    print('samples', n, 'duration %.0f s' % (L['t'][-1] - L['t'][0]))
    run = L['nmot_w'] > 600
    print('\n(a) ps_w vs rl_w by 500-rpm band (engine running, rl_w > 5):')
    print(' band      n    slope hPa/%%  icpt hPa   R2      max|res|  | ps~pvdkds R2')
    out = []
    for lo in range(500, 6500, 500):
        m = run & (L['nmot_w'] >= lo) & (L['nmot_w'] < lo + 500) & (L['rl_w'] > 5)
        if m.sum() < 20: continue
        a, b, r2, mx = fit(L['rl_w'][m], L['ps_w'][m])
        a2, b2, r22, mx2 = fit(L['pvdkds_w'][m], L['ps_w'][m])
        print(' %4d-%4d %5d   %7.3f   %8.1f   %.4f  %7.1f   | %.4f' % (lo, lo + 500, m.sum(), a, b, r2, mx, r22))
        out.append((lo, m.sum(), a, b, r2, mx, r22))
    m = run & (L['rl_w'] > 5)
    print(' all: R2(ps~rl) %.4f  R2(ps~pvdkds) %.4f  R2(ps~mshfm/nmot) %.4f' % (
        fit(L['rl_w'][m], L['ps_w'][m])[2], fit(L['pvdkds_w'][m], L['ps_w'][m])[2],
        fit(L['mshfm_w'][m] / L['nmot_w'][m], L['ps_w'][m])[2]))
    eq = np.abs(L['pvd_w'] - L['pvdkds_w']) < 0.1
    print('\n pvd_w == pvdkds_w (|d|<0.1 hPa): %.1f %% of %d' % (100 * eq.mean(), n))
    print('\n(b) WOT (wdkba > 80 %, pedal > 80 %, nmot > 3000):')
    w = (L['wdkba'] > 80) & (L['wped_w'] > 80) & (L['nmot_w'] > 3000)
    d1 = L['ps_w'][w] - L['pvd_w'][w]; d2 = L['ps_w'][w] - L['pvdkds_w'][w]
    print(' n %d  ps-pvd median %+.0f (p10 %+.0f p90 %+.0f)  ps-pvdkds median %+.0f' % (
        w.sum(), np.median(d1), pct(d1, 10), pct(d1, 90), np.median(d2)))
    print(' rl_w median %.1f %%, ps/rl median %.2f hPa/%%' % (np.median(L['rl_w'][w]), np.median(L['ps_w'][w] / L['rl_w'][w])))
    for lo in range(3000, 6500, 500):
        m = w & (L['nmot_w'] >= lo) & (L['nmot_w'] < lo + 500)
        if m.sum() < 3: continue
        print('  %4d rpm n %3d  ps %6.0f pvd %6.0f pvdkds %6.0f  rl %5.1f  ps-pvd %+5.0f  pssol %6.0f plsol %6.0f' % (
            lo, m.sum(), *(np.median(L[k][m]) for k in ('ps_w', 'pvd_w', 'pvdkds_w', 'rl_w')),
            np.median(L['ps_w'][m] - L['pvd_w'][m]), np.median(L['pssol_w'][m]), np.median(L['plsol_w'][m])))
    # model factor: ps_w = rl_w / fupsrl + pbrint (pbrint ~ the fit intercept of the band);
    # with the true manifold pressure <= pvd at WOT, (ps - b) / (pvd - b) is the factor by which
    # the measured air (HFM -> rl_w) exceeds what the calibrated filling model gives for pvd
    fits = {lo: (a_, b_) for lo, _, a_, b_, *_ in out}
    for lo in range(3000, 6000, 500):
        m = w & (L['nmot_w'] >= lo) & (L['nmot_w'] < lo + 500)
        if m.sum() < 3 or lo not in fits: continue
        a_, b_ = fits[lo]
        k = (L['ps_w'][m] - b_) / (L['pvd_w'][m] - b_)
        print('  %4d rpm: (ps - %.0f) / (pvd - %.0f) median %.3f  -> air above model at ps = pvd: %+.1f %%' % (lo, b_, b_, np.median(k), 100 * (np.median(k) - 1)))
    # where is ps above pvd at all
    ab = run & (L['ps_w'] > L['pvd_w'] + 20)
    print(' ps_w > pvd_w + 20 hPa in %d samples; of those wdkba > 80 %%: %d; rl_w median %.0f %%' % (
        ab.sum(), (ab & (L['wdkba'] > 80)).sum(), np.median(L['rl_w'][ab]) if ab.any() else 0))
    pt = run & (L['wdkba'] < 30) & (L['rl_w'] > 5)
    print(' part throttle (wdkba < 30 %%): ps-pvd median %+.0f, p90 %+.0f' % (np.median(L['ps_w'][pt] - L['pvd_w'][pt]), pct(L['ps_w'][pt] - L['pvd_w'][pt], 90)))
    print('\n(c) gangi:')
    g = L['gangi']
    for v in sorted(set(g)):
        m = g == v
        rs = L['nmot_w'][m] / np.maximum(L['vfzg_w'][m], 0.1)
        mv = m & (L['vfzg_w'] > 1)
        print('  gangi %d: n %4d  vfzg %.1f..%.1f (median %.1f)  nmot median %.0f  nmot/vfzg median %s' % (
            v, m.sum(), L['vfzg_w'][m].min(), L['vfzg_w'][m].max(), np.median(L['vfzg_w'][m]),
            np.median(L['nmot_w'][m]), '%.1f' % np.median(L['nmot_w'][mv] / L['vfzg_w'][mv]) if mv.any() else '-'))
    # episodes of 7
    ep = []; i = 0
    while i < n:
        if g[i] == 7:
            j = i
            while j + 1 < n and g[j + 1] == 7: j += 1
            ep.append((L['t'][i], L['t'][j], L['vfzg_w'][i:j + 1].max(), L['nmot_w'][i:j + 1].mean(),
                       g[i - 1] if i else -1, g[j + 1] if j + 1 < n else -1)); i = j + 1
        else: i += 1
    for e in ep: print('   7 from %.1f to %.1f s, vmax %.1f km/h, nmot mean %.0f, before %d after %d' % e)
    z = (g == 0) & (L['vfzg_w'] > 1)
    print('  gangi 0 while moving (>1 km/h): %d samples' % z.sum())
    print('\n(d) lditv_w: min %.2f max %.2f %%; ldimxak_w max %.2f %%' % (L['lditv_w'].min(), L['lditv_w'].max(), L['ldimxak_w'].max()))
    return L


if __name__ == '__main__':
    main()
