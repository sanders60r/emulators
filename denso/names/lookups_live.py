"""Which map-lookup results are live RAM a logger can read: run each Denso build with the engine
turning and the sensor inputs swept, and check every lookup call the static analysis found
(Denso_Disasm\\out\\lookups_<build>.csv: call PC, table, output RAM) against what the code did.

    python lookups_live.py KEY [KEY ...]        KEY: si6 b1 v8 a2 e3 t3   -> live_<KEY>.json (cwd)

Run (emulated, nothing from a car): power-on, key on 2 s, crank 250 rpm 2 s, idle 750 rpm 3 s, then
1500 / 2500 / 3500 / 5000 rpm 2.5 s each with every analog input moving as its own slow triangle
(10-90 % of full scale, periods 1.5-5 s, as trace_export.py's sweep). The wheel: engine.py (SH7058,
ATU-II) or atu3.py (SH72543R, ATU-III). RAM of every lookup output is sampled every 20 ms.

A lookup output counts as proven live RAM when, in this run:
  - the lookup call at call_pc ran, and
  - the output word was written, and the instruction that wrote it lies right after the call
    (first or last writer PC in call_pc .. call_pc + 0x60, the store of the lookup's result).
Each is recorded with its write count, writer PCs, and the values seen (as float and as integer).
live_<KEY>_samples.json: every output and direct input word, 4 bytes hex per 20 ms sample (for
map_names.py, which names tables by their response).
"""
import collections, csv, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEN = os.path.dirname(HERE)
sys.path.insert(0, DEN); sys.path.insert(0, HERE)
LK = r'D:/Foundation/Denso_Disasm/out/lookups_%s.csv'
BUILD = {'si6': '1E10', 'b1': '1B10', 'v8': 'BH10', 'a2': '13A200', 'e3': '3E10', 't3': 'Polestar'}
TWO_MB = ('a2', 'e3', 't3')
CAMS = [[0, 30, 180, 210, 360, 390, 540, 570], [90, 120, 270, 300, 450, 480, 630, 660]]
PHASES = [('crank', 250, 2.0, False), ('idle', 750, 3.0, False)] + [('sweep%d' % r, r, 2.5, True) for r in (1500, 2500, 3500, 5000)]
NEAR = 0x60


def rows(key):
    out = []
    for r in csv.DictReader(open(LK % BUILD[key], encoding='utf-8')):
        for o, a in zip(r['output'].split(';'), r['output_ram'].split(';')):
            if a: out.append(dict(r, out_ram=int(a.rstrip('~'), 16), out_name=o))
    return out


class Target:
    def __init__(self, key):
        self.key = key
        if key in TWO_MB:
            import ecu2a, sh7254
            self.e = ecu2a.Ecu(key); self.car = self.e.car; self.cpu = self.car.cpu
            self.board = self.car.board; self.hz = sh7254.ICLK; self.full = 4095
            self.chans = list(range(28)) + list(range(40, 49))
            self.ramb = lambda: self.car.chip.bus.ram; self.r0 = sh7254.RAM0
            self.idx = lambda a: a - sh7254.RAM0 if sh7254.RAM0 <= a < sh7254.RAM1 else None
            self.program = self.car.program
        else:
            import dcar, trace_export as T
            path, argv = T.IMAGES[key]
            self.car = dcar.DensoCar(path, argv, log=lambda *a: None); self.cpu = self.car.cpu
            self.board = self.car.busm.board; self.hz = dcar.CPU_HZ; self.full = 1023
            self.chans = list(range(32))
            self.ramb = lambda: self.car.busm.ram; self.r0 = 0xFFFF0000
            self.idx = lambda a: a - 0xFFFF0000 if 0xFFFF0000 <= a < 0xFFFFC000 else None
            self.program = T.NAMES.get(self.car.program, self.car.program)

    def wheel(self):
        if self.key in TWO_MB:
            w = self.car.chip.bus.engine; w.wheel.set(60, 2, CAMS); return w.rpm
        import engine
        e = engine.Engine(self.car); e.wheel(60, 2)
        e.route('TI10 TI0A', [('TI9C TI0B', CAMS[0]), ('TI9D TI0C', CAMS[1])])
        return e.rpm

    def ram(self, a, n):
        i = self.idx(a)
        return bytes(self.ramb()[i:i + n]) if i is not None else None


def run(key, log=print):
    R = rows(key); t = Target(key)
    ins = set()
    for r in R:
        for k in ('x_ram', 'y_ram'):
            if r[k] and not r[k].endswith('~'): ins.add(int(r[k], 16))
    addrs = sorted(a for a in {r['out_ram'] for r in R} | ins if t.idx(a) is not None)
    t.cpu.maps_on((), cap=1 << 16)
    samples = collections.defaultdict(list)
    base = dict(t.board.analog)

    def run_s(s, sweep=False, t0=[0.0]):
        step = t.hz // 1000
        for ms in range(int(round(s * 1000))):
            if sweep and ms % 5 == 0:
                tt = t0[0] + ms / 1000.0
                for k, a in enumerate(t.chans):
                    p = 1.5 + 0.1 * k; x = (tt / p + k / 7.0) % 1.0
                    t.board.analog[a] = int(t.full * (0.1 + 0.8 * (2 * x if x < 0.5 else 2 - 2 * x)))
            t.car.run(step)
            if ms % 20 == 19:
                for a in addrs: samples[a].append(t.ram(a, 4))
        if sweep: t0[0] += s

    run_s(2.5)
    setrpm = t.wheel()
    for name, rpm, s, sw in PHASES:
        setrpm(rpm); run_s(s, sw)
        log('%s %s %d rpm' % (t.program, name, rpm))
    t.board.analog.clear(); t.board.analog.update(base)
    maps = t.cpu.maps_off()
    xc, wc, wf, wl = maps['xc'], maps['wc'], maps['wf'], maps['wl']
    out = []
    for r in R:
        a = r['out_ram']; i = t.idx(a); cp = int(r['call_pc'], 16)
        ran = xc[cp // 2] if cp // 2 < len(xc) else 0
        d = dict(call_pc=r['call_pc'], table=r['table'], kind=r['kind'], data=r['data'], out_ram='0x%08X' % a,
                 x_input=r['x_input'], x_ram=r['x_ram'], y_input=r['y_input'], y_ram=r['y_ram'], ran=ran)
        if i is None: d['why'] = 'not on-chip RAM'; out.append(d); continue
        d['writes'] = wc[i]; d['first_pc'] = '0x%06X' % wf[i]; d['last_pc'] = '0x%06X' % wl[i]
        near = [p for p in (wf[i], wl[i]) if wc[i] and cp <= p <= cp + NEAR]
        S = samples[a]
        fl = [struct.unpack('>f', b)[0] for b in S]
        d['distinct'] = len(set(S))
        fin = [v for v in fl if v == v and abs(v) < 1e9]
        d['float_min'] = min(fin) if fin else None; d['float_max'] = max(fin) if fin else None
        d['u32_min'] = min(int.from_bytes(b, 'big') for b in S) if S else None
        d['u32_max'] = max(int.from_bytes(b, 'big') for b in S) if S else None
        d['proven'] = bool(ran and near)
        if not d['proven']:
            d['why'] = 'call did not run' if not ran else 'not written' if not wc[i] else 'written elsewhere (writers %s / %s)' % (d['first_pc'], d['last_pc'])
        out.append(d)
    json.dump(dict(build=BUILD[key], program=t.program, phases=PHASES, rows=out), open('live_%s.json' % key, 'w'), indent=1)
    json.dump({'0x%08X' % a: ''.join(b.hex() for b in v) for a, v in samples.items()}, open('live_%s_samples.json' % key, 'w'))
    c = collections.Counter('proven' if d.get('proven') else d.get('why', '?').split(' (')[0] for d in out)
    log('%s: %d lookup outputs: %s' % (t.program, len(out), dict(c)))
    return out


if __name__ == '__main__':
    for k in sys.argv[1:]: run(k)
