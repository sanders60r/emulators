"""Name unnamed Denso tables by calling every lookup directly in the emulator on one fixed input grid.

    python grid.py [key ...]        (cwd: the scratch folder; keys si6 b1 v8 a2 e3 t3, default all)
        -> grid_<key>.json (each table's response), map_names_<key>.json for v8 a2 e3 t3,
           map_names_check.txt (the self-test)

map_names.py compared tables on whatever inputs the sensor sweep happened to reach, which two builds
rarely share. Here each build is booted (key on, 1.5 s, so any calibration copied to RAM is there),
then the CPU is stopped and every table's own lookup routine is called with the same inputs on every
build: x (and y) over the grid G below. The call is the ECU's own code: the registers are set as the
code sets them before its calls (learnt from register logs at the routine entries, see CONV), the
return address is a stop address, the CPU runs to it alone (no interrupts, no peripherals) and fr0 is
the result. The CPU state and the stack bytes below r15 are put back after each call.

A target table and a reference table agree when at least AGREE of the grid points give equal outputs
(within 0.05 %) and the response has at least MIN_OUT distinct values on the grid. A table is named
when every agreeing reference carries the same name (unique). References: the named tables of the
other builds (DAMOS on 1E10 / 1B10, the XDFs' on the 2 MB builds; axis-variable titles do not name).
The self-test names the named tables of 1B10 and the 2 MB builds from the other builds as if they had
no names and counts how often the name found is their own.
"""
import sys, os, csv, json, struct, ctypes, collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from lookup_channels import _sym

BUILD = {'si6': '1E10', 'b1': '1B10', 'v8': 'BH10', 'a2': '13A200', 'e3': '3E10', 't3': 'Polestar'}
SHOW = dict(BUILD, t3='13T300')
KEYS = ['si6', 'b1', 'v8', 'a2', 'e3', 't3']
TARGETS = ['v8', 'a2', 'e3', 't3']
TWO_MB = ('a2', 'e3', 't3')
# lookup routine -> how its arguments are passed. 'rec': r4 = the record (pointer triple / pair to the
# descriptors); '2mb': the record column is the data descriptor, the axis descriptors follow it at +0x10
# (and +0x20): curve r4 = x axis, r5 = data; map r4 = x axis, r5 = y axis, r6 = data. Inputs fr4 (x), fr5 (y).
CONV = {'si6': {0x94B14: 'rec', 0x94B30: 'rec'}, 'b1': {0x9497C: 'rec', 0x94998: 'rec'},
        'v8': {0x3D21C: 'rec', 0x3D2FC: 'rec'},
        'a2': {0xFAE68: '2mb', 0xFAEAA: '2mb'}, 'e3': {0xFA774: '2mb', 0xFA7B6: '2mb'}, 't3': {0xFC608: '2mb', 0xFC64A: '2mb'}}
def _grid():
    g = [-40, -30, -20, -15, -10, -5, -2, -1, -0.5, -0.2, -0.1]
    g += [round(0.05 * i, 2) for i in range(20)] + [round(1 + 0.1 * i, 1) for i in range(10)]
    g += [2 + 0.5 * i for i in range(16)] + list(range(10, 100, 5)) + list(range(100, 300, 20))
    g += list(range(300, 1000, 50)) + list(range(1000, 8001, 250))
    return [float(v) for v in g]
G = _grid()                  # one grid for every input of every build (128 values, -40 .. 8000)
GM = G[::2]                  # the map grid: every other value on each axis (64 x 64)
STOP = 0x1FFFFE
MIN_OUT, AGREE, TOL = 3, 0.97, 5e-4


def fbits(v): return struct.unpack('>I', struct.pack('>f', v))[0]
def bitsf(u): return struct.unpack('>f', struct.pack('>I', u))[0]


class Caller:
    def __init__(self, key):
        self.key = key
        if key in TWO_MB:
            import ecu2a
            self.e = ecu2a.Ecu(key); self.ram = self.e.car.chip.bus.ram; self.r0 = ecu2a.RAM[0]
        else:
            from ecu import Ecu
            self.e = Ecu(key); self.ram = self.e.bus.ram; self.r0 = 0xFFFF0000
        self.e.run_ms(1500)
        self.cpu = self.e.cpu; self.s = self.cpu.s
        self.size = ctypes.sizeof(self.s)

    def call(self, fn, regs, x, y=0.0):
        s = self.s
        saved = ctypes.string_at(ctypes.addressof(s), self.size)
        sp = (s.r[15] - 0x100) & ~3
        lo = sp - 0x400 - self.r0
        mem = bytes(self.ram[lo:sp - self.r0])
        for i, v in regs.items(): s.r[i] = v
        s.r[15] = sp; s.f[4] = fbits(x); s.f[5] = fbits(y)
        s.pr = STOP; s.pc = fn; s.in_slot = 0
        n = self.cpu.run_until(200000, STOP)
        out = bitsf(s.f[0]) if s.pc == STOP else None
        ctypes.memmove(ctypes.addressof(s), saved, self.size)
        self.ram[lo:sp - self.r0] = mem
        return out


def tables(key):
    """distinct (data, kind, routine, regs, name) of the build's lookup calls that use a known routine"""
    seen = {}
    for r in csv.DictReader(open(r'D:/Foundation/Denso_Disasm/out/lookups_%s.csv' % BUILD[key], encoding='utf-8')):
        if not r['lookup'] or not r['record']: continue
        fn = int(r['lookup'], 16); conv = CONV[key].get(fn)
        if not conv: continue
        rec = int(r['record'], 16)
        if conv == 'rec': regs = {4: rec}
        elif r['kind'] == 'curve': regs = {4: rec + 0x10, 5: rec}
        else: regs = {4: rec + 0x10, 5: rec + 0x20, 6: rec}
        k = (r['data'], r['kind'])
        if k in seen: continue
        seen[k] = dict(data=r['data'], kind=r['kind'], fn=fn, regs=regs, table=r['table'], name=_sym(r['table']), call=r['call_pc'])
    return list(seen.values())


def respond(key, log=print):
    c = Caller(key); out = []
    for t in tables(key):
        if t['kind'] == 'curve': pts = [c.call(t['fn'], t['regs'], x) for x in G]
        else: pts = [c.call(t['fn'], t['regs'], x, y) for x in GM for y in GM]
        if any(p is None for p in pts): t['bad'] = 'call did not return'; pts = []
        t['resp'] = pts; t['regs'] = {str(k): v for k, v in t['regs'].items()}
        out.append(t)
    json.dump(dict(build=SHOW[key], grid=G, map_grid=GM, tables=out), open('grid_%s.json' % key, 'w'))
    log('%s: %d tables called on the grid' % (SHOW[key], len(out)))
    return out


def close(a, b): return a == b or abs(a - b) <= TOL * max(1.0, abs(a), abs(b))


def agree(t, r):
    a, b = t['resp'], r['resp']
    if len(a) != len(b) or not a: return False
    fin = [(x, y) for x, y in zip(a, b) if x == x and y == y]
    if len(fin) < 0.9 * len(a): return False
    if len({round(x, 6) for x, _ in fin}) < MIN_OUT: return False
    return sum(close(x, y) for x, y in fin) >= AGREE * len(fin)


def name_build(tk, ALL, refs):
    out = {}
    for t in ALL[tk]:
        hits = {}
        for r in refs:
            if r['k'] == tk or r['kind'] != t['kind']: continue
            if agree(t, r): hits.setdefault(r['name'], r)
        if len(hits) == 1:
            n, r = next(iter(hits.items()))
            out[t['data']] = dict(name=n, why='grid response equals %s table %s (data %s): %s called directly in the emulator on the fixed grid '
                                  '(%d points), %d%%+ equal within 0.05 %%, the only name that agrees (target data %s)'
                                  % (SHOW[r['k']], n, r['data'], t['kind'], len(t['resp']), int(AGREE * 100), t['data']))
    return out


def main(keys):
    ALL = {}
    for k in KEYS:
        if k in keys or not os.path.exists('grid_%s.json' % k): ALL[k] = respond(k)
        else: ALL[k] = json.load(open('grid_%s.json' % k))['tables']
        for t in ALL[k]: t['k'] = k
    refs = [t for k in KEYS for t in ALL[k] if t['name'] and t['resp']]
    L = []; tot = ok = 0
    for tk in ['b1', 'a2', 'e3', 't3']:
        have = {t['data']: t['name'] for t in ALL[tk] if t['name']}
        for d, g in name_build(tk, ALL, refs).items():
            if d not in have: continue
            tot += 1; ok += g['name'] == have[d]
            if g['name'] != have[d]: L.append('%s %s: has %s, found %s (%s)' % (SHOW[tk], d, have[d], g['name'], g['why']))
    L.insert(0, 'self-test: %d named tables named again from the other builds, %d with their own name' % (tot, ok))
    open('map_names_check.txt', 'w').write('\n'.join(L) + '\n'); print('\n'.join(L[:20]))
    for tk in TARGETS:
        got = name_build(tk, ALL, refs)
        new = {d: g for d, g in got.items() if not any(t['name'] for t in ALL[tk] if t['data'] == d)}
        json.dump(new, open('map_names_%s.json' % tk, 'w'), indent=1)
        print(SHOW[tk], 'tables', len(ALL[tk]), 'unnamed', sum(1 for t in ALL[tk] if not t['name']), 'named by the grid:', len(new))


if __name__ == '__main__':
    main(sys.argv[1:] or KEYS)
