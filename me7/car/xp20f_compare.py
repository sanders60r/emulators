"""xp20f_compare.py: two xp20f_bench runs side by side, sample by sample (same drive, same sample times).
   python car/xp20f_compare.py a.json b.json
For each channel: samples equal, largest difference and where. Below 2560 hPa XP should give the stock bytes where its
words are stock-derived (boost-control bytes, LDE, target) and differ by the model's half-unit rounding elsewhere."""
import sys, json
a, b = (json.load(open(p)) for p in sys.argv[1:3])
ra, rb = a['rows'], b['rows']
n = min(len(ra), len(rb))
print('%s vs %s: %d / %d samples, compared %d' % (a['scenario'], b['scenario'], len(ra), len(rb), n))
print('  resets %s / %s; stored %s / %s' % (a['resets'], b['resets'], a['stored'], b['stored']))
keys = ['t', 'nmot', 'ps_true', 'pvdk', 'rl', 'rlsol', 'ps', 'pvdkds', 'plsol_w', 'pssol_w', 'plsolb', 'pvdkdsb', 'lde', 'ovb', 'ldtvm',
        'kfldimx_ax', 'zwout', 'ti', 'dp', 'krkte', 'rlp', 'ratio_ms', 'ratio_pv', 'pvdkc', 'mshfm', 'wdkba', 'lamsbg', 'udsl']
for k in keys:
    d = [(abs(ra[i][k] - rb[i][k]), i) for i in range(n) if isinstance(ra[i].get(k), (int, float)) and isinstance(rb[i].get(k), (int, float))]
    if not d: continue
    eq = sum(1 for x, i in d if x == 0); worst = max(d)
    rel = [x / max(1e-9, abs(ra[i][k])) for x, i in d if abs(ra[i][k]) > 1e-6]
    print('  %-11s equal %3d/%3d  max |d| %10.4f at %6.2f s (%s %s)  median rel %.4f%%' % (
        k, eq, len(d), worst[0], ra[worst[1]]['t'], ra[worst[1]][k], rb[worst[1]][k], 100 * sorted(rel)[len(rel) // 2] if rel else 0))
