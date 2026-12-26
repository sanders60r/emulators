"""Name unnamed Denso tables by their response under the emulator sweep.

    python map_names.py            (cwd: the folder with live_<key>.json and live_<key>_samples.json)
        -> map_names_<key>.json for v8 a2 e3 t3, map_names_check.txt (the self-test)

lookups_live.py samples every lookup output and every direct lookup input every 20 ms while the
engine turns and the analog inputs are swept. For one lookup call that gives points
(x, y) -> output. Denso keeps its variables as floats in physical units, so the same table in two
builds gives the same output for the same input values, whatever the RAM addresses are.

A point is used only when the inputs and the output held the same value over two samples in a row
(no lag between an input change and the lookup that follows it). A target call and a reference
call agree when, on the input values both runs reached (equal within 0.05 %; for a curve, also
between two reference points less than 1 % of the swept range apart, interpolated), the outputs are
equal within 0.05 %. A table is named when:
  - at least MIN_PTS shared input points, at least MIN_OUT distinct outputs among them,
  - at least 97 % of them agree,
  - every reference that passes carries the same name (the name is unique), and
  - no other call of the same target table passes for a different name.
References: the tables named in 1E10 and 1B10 (DAMOS) and the named tables of the 2 MB XDFs.

The self-test names the 1B10 and the named 2 MB tables as if they had no names, from the other
builds, and counts how often the name found is the name they have (map_names_check.txt).
"""
import json, os, re, sys, struct, collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lookup_channels import _sym

KEYS = ['si6', 'b1', 'v8', 'a2', 'e3', 't3']
TARGETS = ['v8', 'a2', 'e3', 't3']
MIN_PTS, MIN_OUT, AGREE, TOL = 8, 3, 0.97, 5e-4


def f32(h): return struct.unpack('>f', bytes.fromhex(h))[0]


def series(S, a):
    h = S.get('0x%08X' % a)
    return [f32(h[i:i + 8]) for i in range(0, len(h), 8)] if h else None


def key(v): return round(v, 4) if abs(v) < 10 else float('%.5g' % v)


def calls(k):
    R = json.load(open('live_%s.json' % k))['rows']; S = json.load(open('live_%s_samples.json' % k))
    out = []
    for r in R:
        if not r['proven'] or not r['x_ram'] or r['x_ram'].endswith('~') or r['y_ram'].endswith('~'): continue
        if ';' in r['x_ram'] or ';' in r['y_ram']: continue
        o = series(S, int(r['out_ram'], 16)); x = series(S, int(r['x_ram'], 16))
        y = series(S, int(r['y_ram'], 16)) if r['y_ram'] else None
        if not o or not x or (r['y_ram'] and not y): continue
        pts = {}
        for i in range(1, len(o)):
            if o[i] != o[i - 1] or x[i] != x[i - 1] or (y and y[i] != y[i - 1]): continue
            if any(v != v or abs(v) > 1e7 for v in (o[i], x[i]) + ((y[i],) if y else ())): continue
            pts[(x[i], y[i] if y else 0.0)] = o[i]
        if len(pts) < MIN_PTS: continue
        cx = None
        if r['kind'] == 'curve':
            xs = sorted(pts); cx = ([p[0] for p in xs], [pts[p] for p in xs], (xs[-1][0] - xs[0][0]) or 1.0)
        out.append(dict(k=k, cx=cx, call=r['call_pc'], data=r['data'], kind=r['kind'], table=r['table'], name=_sym(r['table']), pts=pts))
    return out


def close(a, b): return abs(a - b) <= TOL * max(1.0, abs(a), abs(b))


def interp(r, x):
    """a curve's output between two reference points that bracket x closely (1 % of the swept range)"""
    import bisect
    xs, os_, span = r['cx']
    i = bisect.bisect_left(xs, x)
    if i == 0 or i >= len(xs): return None
    x0, x1 = xs[i - 1], xs[i]
    if x1 - x0 > 0.01 * span or x1 == x0: return None
    return os_[i - 1] + (os_[i] - os_[i - 1]) * (x - x0) / (x1 - x0)


def compare(t, r):
    """(shared points, agreeing points, distinct outputs among shared)"""
    idx = collections.defaultdict(list)
    for (x, y), o in r['pts'].items(): idx[key(x)].append((x, y, o))
    sh = ag = 0; outs = set()
    for (x, y), o in t['pts'].items():
        best = None
        for kx in (key(x),):
            for xr, yr, orr in idx.get(kx, ()):
                if close(x, xr) and close(y, yr): best = orr; break
        if best is None and t['kind'] == 'curve' and r['cx']:
            best = interp(r, x)
        if best is None: continue
        sh += 1; outs.add(round(o, 5)); ag += close(o, best)
    return sh, ag, len(outs)


def name_build(tk, refs):
    T = [c for c in ALL[tk]]
    found = collections.defaultdict(dict)    # data -> {name: (call, ref, stats)}
    for t in T:
        hits = {}
        for r in refs:
            if r['k'] == tk or not r['name'] or r['kind'] != t['kind']: continue
            sh, ag, no = compare(t, r)
            if sh >= MIN_PTS and no >= MIN_OUT and ag >= AGREE * sh:
                hits.setdefault(r['name'], (t['call'], r['k'], r['call'], sh, ag, no))
        for n, s in hits.items(): found[t['data']][n] = s
    out = {}
    for d, H in found.items():
        if len(H) != 1: continue
        n, (call, rk, rcall, sh, ag, no) = next(iter(H.items()))
        out[d] = dict(name=n, why='sweep response equals %s table %s (call %s): %d/%d shared input points agree, %d distinct outputs (target call %s)'
                      % (BUILD[rk], n, rcall, ag, sh, no, call))
    return out


BUILD = {'si6': '1E10', 'b1': '1B10', 'v8': 'BH10', 'a2': '13A200', 'e3': '3E10', 't3': '13T300'}
if __name__ == '__main__':
    ALL = {k: calls(k) for k in KEYS}
    for k in KEYS: print(k, 'calls with usable points:', len(ALL[k]), 'named:', sum(1 for c in ALL[k] if c['name']))
    refs = [c for k in KEYS for c in ALL[k] if c['name']]
    # self-test: name the named tables of b1 / a2 / e3 / t3 from the other builds' names
    L = []; tot = ok = 0
    for tk in ['b1', 'a2', 'e3', 't3']:
        have = {c['data']: c['name'] for c in ALL[tk] if c['name']}
        got = name_build(tk, refs)
        for d, g in got.items():
            if d not in have: continue
            tot += 1; ok += g['name'] == have[d]
            if g['name'] != have[d]: L.append('%s %s: has %s, found %s (%s)' % (BUILD[tk], d, have[d], g['name'], g['why']))
    L.insert(0, 'self-test: %d named tables named again from the other builds, %d with their own name' % (tot, ok))
    open('map_names_check.txt', 'w').write('\n'.join(L) + '\n'); print(L[0]); print('\n'.join(L[1:15]))
    for tk in TARGETS:
        got = name_build(tk, refs)
        new = {d: g for d, g in got.items() if not any(c['name'] for c in ALL[tk] if c['data'] == d)}
        json.dump(new, open('map_names_%s.json' % tk, 'w'), indent=1)
        print(BUILD[tk], 'unnamed tables named:', len(new))
