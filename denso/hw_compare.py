"""Prove that a refactor of the 2 MB Denso emulator (sh2acore, sh7254.py, atu3.py, periph.py, ...) does
not change its behaviour: run the same scenario on two copies of the denso folder, in separate
processes, and compare the whole visible state at every checkpoint.

    python hw_compare.py all --src NEW --ref REF [--jobs 6] [--builds e3,a2,t3] [--scenarios ...]
        REF: a denso folder, or a folder of recordings made by `all --src REF --out DIR` (no --ref)
    python hw_compare.py record --src DIR --build e3|a2|t3 --scenario S --out FILE
    python hw_compare.py compare A B            exit 0 equal, 1 different, 2 not comparable
    python hw_compare.py inventory --src DIR    model attributes the comparison does not look at

Scenarios (SCEN has the lengths): off, idle, pull, diag, odd, poke. --every N makes a checkpoint every N
instructions (default 160000 = 1 emulated ms; odd and poke checkpoint after each random step); both
sides must use the same value, because the end of a Chip.run is itself a slice boundary. --scale
F shortens or lengthens a scenario, --seed changes odd / poke. --dll NAME and --hw c|py pick the core and
the peripherals of the --src side; DENSO_HW and SH2ACORE_DLL in the caller's environment are ignored,
and every recording states what really ran.

A checkpoint is icount plus one digest per field group (GROUPS). On a difference both sides are run
again up to that checkpoint with --dump-at and the differing fields are named. Fields are read
through the attribute names of the original Python models only; ctypes arrays, lists and tuples
compare equal when their contents do, bools count as ints, a zero count in a counter equals a
missing one. A field one side does not have reads '<missing>' and is a difference.

The immobiliser is only observed: no scenario writes its RAM or sends it CAN frames.
"""
import argparse, hashlib, math, os, pickle, random, struct, subprocess, sys, time, traceback, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = 1
HZ = 160_000_000; MS = HZ // 1000
RAM0 = 0xFFF80000
_A = r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/'
IMG = {'a2': _A + 'SI6T_13A200_030_Y283_352_US_PS/Randy Stage 3 Tune FLASH.bin',        # as names/ecu2a.IMG
       'e3': _A + 'V_E6T30_70_3E10/3.0_t6_ori.bin',
       't3': _A + 'SI6T_13T300_Y283_352_EU_350H/Copy of V60_Polestar_ori.bin'}
BUILDS = ('e3', 'a2', 't3')
CAMS = [[0, 30, 240, 270, 360, 390, 600, 630], [90, 120, 270, 300, 450, 480, 630, 660]]  # prove2a.CAMS_2A
MISSING = '<missing>'

# ------------------------------------------------------------------ what is compared
# kinds: '' ints / nested lists; 'f' floats (by repr); 'c' counter or sparse array (zeros dropped); 'b' bytes
CPU_S = 'r f sr gbr vbr mach macl pr pc fpul fpscr halted icount tbr ibnr ibcr last_vec bank bank_saves bank_overflows unknown_ops'
CPU_SLOT = 'in_slot slot_ slot_pc slot_pcrel trap'          # delay-slot / FPU-trap working fields
GROUPS = [                                                   # (group, path from the car, fields)
    ('cpu', 'cpu.s', CPU_S), ('cpu_slot', 'cpu.s', CPU_SLOT), ('ram', 'chip.bus', 'ram:b'),
    ('intc', 'chip.bus.intc', 'ipr sintr icr0 icr1 irqrr taken:c'),
    ('cmt', 'chip.bus.cmt', 'cmstr cmcr cmsr cnt cor frac matches cmsr_read'),
    ('wdt', 'chip.bus.wdt', 'v writes:c'),
    ('atu', 'chip.bus.atu', 'enr pscr tcra a_base a_t0'),
    ('atua', 'chip.bus.atua', 'tior1 tior2 tsr tier read1 icr captures'),
    ('atub', 'chip.bus.atub', 'tcr tior tsr tier read1 b0_base b0_t0 b0_cmp icrb0 ocrb0 tcntb1 ocrb1 icrb1 icrb2 ldb '
                              'rldb tcntb2 pim ev_t ev_int b6_base b6_t0 ocrb6 ocrb7 b6_cmp b3 b4_base b4_t0 b5 cclr '
                              'agckm events'),
    ('atuc', 'chip.bus.atuc', 'tstr tcr tier tior tsr read1 gr base t0 seen matches:c captures:c'),
    ('atud', 'chip.bus.atud', 'tstr tcr base t0'),
    ('atue', 'chip.bus.atue', 'tstre tcr tier rld tsr psc sstr cyl dtr crld drld cnt frac read1 matches'),
    ('atuf', 'chip.bus.atuf', 'tstr tcr tier tsr period high pwm:f next:f captures'),
    ('atug', 'chip.bus.atug', 'tstr tcr tsr cnt ocr frac read1 matches'),
    ('wheel', 'chip.bus.engine.wheel', 'rpm:f deg:f t:f teeth missing cams i edges_seen:c'),
    ('rspi', 'chip.bus.rspi', 'done spsr read1 rx tx keep:c count'),
    ('dmac', 'chip.bus.dmac', 'sar dar tcr chcr chfr temsk rsar rdar rtcr arcr rarcr read1 dmaor dmafr done'),
    ('adc', 'chip.bus.adc', 'csr ref read1 cer ans adr busy scans keep:c'),
    ('rcan', 'chip.bus.rcan', 'mcr irr imr txpr txack aback rxpr rfpr mbimr umsr busy inflight rx dropped mem:b'),
    ('fcu', 'chip.bus.fcu', 'keep:c stat0 stat1 entry bcstat busy_until fmodr state prog cmd fram:b eep:b'),
    ('io', 'chip.bus', 'io:c'),
    ('board', 'board', 'pins:c now nmi analog:c timed'),
    ('mux', 'board', 'mux_in:f'),
    ('afsensor', 'plant', 'T:f Tr:f lam:f lam_cat:f vip:f fb_phase:f acc per fb_edges MIX:f'),
    ('spiic', 'ic', 'reg:c sel frames bad_cmd reads:c'),
]
FINAL = [('intc', 'chip.bus.intc', 'taken:c'), ('bus', 'chip.bus', 'log:c first:d io:d unmapped:c'),
         ('board', 'board', 'seen:c'), ('adc', 'chip.bus.adc', 'unmodelled:c'), ('dmac', 'chip.bus.dmac', 'unmodelled:c'),
         ('fcu', 'chip.bus.fcu', 'log:c writes'), ('rspi', 'chip.bus.rspi', 'count log'),
         ('atuc', 'chip.bus.atuc', 'matches:c captures:c'), ('atua', 'chip.bus.atua', 'captures'),
         ('atuf', 'chip.bus.atuf', 'captures'), ('atug', 'chip.bus.atug', 'matches'), ('cmt', 'chip.bus.cmt', 'matches'),
         ('atue', 'chip.bus.atue', 'matches'), ('cpu', 'cpu', 'cb_errors unknown_ops'), ('can', 'bus', 'sent dropped')]
# extra digests kept by the recorder itself: frames the ECU sent, and what the scenario did / was answered
NAMES = [g[0] for g in GROUPS] + ['can_tx', 'actions']
# attributes looked at by nobody on purpose: wiring between models, tables, working caches
NOT_STATE = {'regs', 'bus', 'atu', 'tb', 'adc', 'dmac', 'board', 'sources', 'now', 'b', 'ram_at', 'ev', 'angles', 'pclk_hz',
             'store', '_bytewrite', 'log', 'unmodelled', 'writes', 'seen', 'sci_dev', 'sci_log', 'spi_dev', 'cpu', 'plants',
             'models', 'first', 'unmapped', 'flash', 'engine', '_mcache'}


def norm(x):
    """plain ints, floats, None, strings, bytes and lists of them, whatever container it came in"""
    if x is None or isinstance(x, (str, float)): return x
    if isinstance(x, int): return int(x)
    if isinstance(x, (bytes, bytearray, memoryview)): return bytes(x)
    if isinstance(x, dict): return {key(k): norm(v) for k, v in x.items()}
    if hasattr(x, '__iter__') or hasattr(x, '__getitem__'): return [norm(v) for v in x]
    return norm(x.value) if hasattr(x, 'value') else repr(x)


def key(k): return tuple(key(i) for i in k) if isinstance(k, (tuple, list)) else int(k) if isinstance(k, int) else k


def floats(x):
    if isinstance(x, dict): return {key(k): floats(v) for k, v in x.items()}
    if x is None or callable(x): return norm(x) if x is None else 'function'
    if isinstance(x, (int, float)): return repr(float(x))
    return [floats(v) for v in x]


def blob(x):
    try: return bytes(x)
    except TypeError: return [blob(v) for v in x]              # a list of byte arrays (rcan.mem)


def sparse(x):
    if not hasattr(x, 'items'): x = dict(enumerate(x))
    return {key(k): int(v) for k, v in x.items() if v}


KIND = {'': norm, 'f': floats, 'b': blob, 'c': sparse, 'd': norm}


def resolve(car, path):
    o = car
    for p in path.split('.'): o = getattr(o, p, None)
    return o


def compile_groups(car, groups):
    out = []
    for g, path, fields in groups:
        o = resolve(car, path)
        out.append((g, o, [(f.partition(':')[0], KIND[f.partition(':')[2]]) for f in fields.split()]))
    return out


def read_group(o, fields):
    if o is None: return None                                  # this scenario has no such part
    out = []
    for f, k in fields:
        v = getattr(o, f, MISSING)
        out.append((f, v if v is MISSING else k(v)))
    return out


def canon(x):
    if isinstance(x, dict): return '{%s}' % ','.join(sorted('%r:%s' % (k, canon(v)) for k, v in x.items()))
    if isinstance(x, bytes) and len(x) > 64: return 'crc%08X/%d' % (zlib.crc32(x), len(x))
    if isinstance(x, list): return '[%s]' % ','.join([canon(v) for v in x])
    return repr(x)


def digest(vals):
    if vals is None: return b'\0' * 8
    return hashlib.blake2b(';'.join([canon(v) for _, v in vals]).encode(), digest_size=8).digest()


# ------------------------------------------------------------------ recording
def setup_src(src, dll=None, hw=None):
    """import the emulator from src and nowhere else"""
    src = os.path.abspath(src)
    sys.dont_write_bytecode = True                             # the reference copy is not to be touched
    for k, v in (('SH2ACORE_DLL', dll), ('DENSO_HW', hw)):     # never by accident from the caller's environment
        os.environ.pop(k, None)
        if v: os.environ[k] = v
    if os.path.normcase(src) != os.path.normcase(HERE):
        sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or '.')) != os.path.normcase(HERE)]
    sys.path.insert(0, src)
    import sh7254, sh2afast, atu3, periph, dcar2a, afsensor, spiic
    check_src(src)
    return dcar2a, afsensor, spiic


def check_src(src):
    n = lambda p: os.path.normcase(os.path.abspath(p))
    for m in ('sh7254', 'sh2afast', 'atu3', 'periph', 'dcar2a', 'afsensor', 'spiic'):
        f = getattr(sys.modules[m], '__file__', '')
        if n(os.path.dirname(f)) != n(src): sys.exit('%s came from %s, not from --src %s' % (m, f, src))
    names = {os.path.splitext(f)[0] for f in os.listdir(HERE) if f.endswith('.py')} | \
            {os.path.splitext(f)[0] for f in os.listdir(src) if f.endswith(('.py', '.pyd'))}
    for m in names & set(sys.modules):                         # any other module of the folder, new ones too
        f = getattr(sys.modules[m], '__file__', None)
        if f and m != 'hw_compare' and n(os.path.dirname(f)) != n(src): sys.exit('%s came from %s, not from --src' % (m, f))


def src_hash(src):
    out = {}
    for f in sorted(os.listdir(src)):
        if f.endswith(('.py', '.pyd', '.dll')) and f != 'hw_compare.py':
            out[f] = hashlib.blake2b(open(os.path.join(src, f), 'rb').read(), digest_size=8).hexdigest()
    return out


class Stop(Exception): pass


class Rec:
    """one run: the car, the checkpoints, the CAN frames seen and the scenario's own actions"""
    def __init__(self, src, build, scenario, every=MS, seed=1, scale=1.0, dump_at=None, max_cp=None, dll=None, hw=None):
        self.mods = setup_src(src, dll, hw); self.src = os.path.abspath(src)
        self.head = dict(version=VERSION, build=build, scenario=scenario, every=every, seed=seed, scale=scale, dll=dll, hw=hw)
        self.build = build; self.every = every; self.scale = scale; self.dump_at = dump_at; self.max_cp = max_cp
        self.rng = random.Random('%s/%s/%d' % (scenario, build, seed))
        self.rows = []; self.dumps = {}; self.final = {}; self.wall = 0.0; self.spent = 0
        self.frames = []; self.nframes = 0; self.fcrc = 0; self.acts = []; self.acrc = 0
        self.fresh = []                                        # frames of the last run() (diag's tester)

    def make(self, plants, argv=()):
        dcar2a, afsensor, spiic = self.mods
        c = self.car = dcar2a.DensoCar2A(IMG[self.build], list(argv), log=lambda s: None)
        c.ic = spiic.attach(c) if plants else None
        c.plant = afsensor.attach(c) if plants else None
        self.bus = c.chip.bus; self.groups = compile_groups(c, GROUPS)
        import sh2afast
        dll = os.path.abspath(sh2afast.lib()._name)
        if os.path.normcase(os.path.dirname(dll)) != os.path.normcase(self.src): sys.exit('the core came from ' + dll)
        self.head['ran'] = '%s, peripherals %s' % (os.path.basename(dll), type(self.bus).__module__)
        return c

    def act(self, *a):
        self.acts.append(a); self.acrc = zlib.crc32(repr(a).encode(), self.acrc)

    def step(self, n):
        """n instructions, then a checkpoint"""
        c = self.car; t = time.perf_counter(); i0 = c.cpu.icount
        c.chip.run(n)
        self.wall += time.perf_counter() - t; self.spent += c.cpu.icount - i0
        self.checkpoint()

    def checkpoint(self):
        c = self.car; k = len(self.rows); now = int(c.cpu.icount)
        r = self.bus.rcan
        self.fresh = [(now, ch, int(f[0]), int(f[1]), bytes(f[2])) for ch in range(2) for f in r.tx[ch]]
        c.bus.collect()
        for f in self.fresh: self.fcrc = zlib.crc32(repr(f).encode(), self.fcrc); self.nframes += 1
        dump = self.dump_at is not None and k in (self.dump_at - 1, self.dump_at)
        row = [struct.pack('<Q', now)]; full = {}
        for g, o, fields in self.groups:
            v = read_group(o, fields); row.append(digest(v))
            if dump and v is not None: full[g] = dict(v)
        row.append(struct.pack('<II', self.nframes, self.fcrc)); row.append(struct.pack('<II', self.acrc, 0))
        self.rows.append(b''.join(row))
        if dump:
            full['can_tx'] = dict(total=self.nframes, frames=[list(f) for f in self.fresh])
            full['actions'] = dict(since_last=[list(map(norm, a)) for a in self.acts])
            self.dumps[k] = full
        self.acts = []
        if self.dump_at is not None and k >= self.dump_at or self.max_cp and k + 1 >= self.max_cp: raise Stop

    def ms(self, ms, tick=None):
        """run ms emulated milliseconds in --every steps; tick() before each"""
        end = self.car.cpu.icount + int(ms * MS)
        while self.car.cpu.icount < end:
            if tick: tick()
            self.step(int(min(self.every, end - self.car.cpu.icount)))

    def end_records(self, prefix=''):
        for g, o, fields in compile_groups(self.car, FINAL):
            v = read_group(o, fields)
            if v is not None: self.final[prefix + g] = dict(v)

    def finish(self, out, error=None):
        if hasattr(self, 'car'): self.end_records()
        self.head.update(src=self.src, hash=src_hash(self.src), wall=self.wall, emulated=self.spent / HZ, error=error)
        d = dict(head=self.head, names=NAMES, n=len(self.rows), rows=b''.join(self.rows), dumps=self.dumps, final=self.final)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        tmp = out + '.tmp'
        with open(tmp, 'wb') as f: f.write(zlib.compress(pickle.dumps(d, 4), 6))
        os.replace(tmp, out)


# ------------------------------------------------------------------ scenarios
def _interp(pts, x):
    if x <= pts[0][0]: return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1: return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def _counts(tab, v): return int(round(_interp(sorted((y, x) for x, y in tab), v)))


# sensor curves (counts, unit): copies of vj2534/server.py DensoPull
MAP = [(1000, 28.39), (3400, 229.2), (3800, 253.3)]
BOOST = [(400, 25.78), (1600, 122.3), (2800, 218.9), (3800, 299.4)]
MAF = [(600, 0.41), (1000, 3.03), (1400, 10.68), (1800, 25.4), (2200, 53.44), (2600, 98.57), (3000, 160.69), (3400, 250.49), (3800, 363.42)]
IAT = [(200, 110.0), (1000, 47.5), (1800, 23.75), (2600, 4.4), (3800, -33.1)]
CAT = [(600, 103.1), (1400, 65.0), (2200, 40.6), (3000, 17.5), (3800, -16.9)]
AMB = [(200, 87.5), (1000, 58.0), (1800, 35.0), (2600, 16.5), (3800, -22.0)]
THR = [(600, 3.94), (3400, 105.66)]
THR2 = [(600, 80.0), (1000, 47.84), (1400, 34.12), (1800, 26.67), (2200, 21.57), (2600, 18.43), (3000, 15.69)]
TARGET = {'e3': 0xFFF8F620, 'a2': 0xFFF8E308, 't3': 0xFFF8E3A4}


def warm(R, argv=()):
    """server.py --engine: plants, warm board"""
    c = R.make(True, argv)
    c.board.analog.update({0: 600, 6: 1840, 10: 2048, 18: 560, 21: 500, 23: 1700, 14: int(14 / 20 * 4095),
                           4: _counts(MAP, 100.0), 2: _counts(IAT, 30.0), 25: _counts(AMB, 20.0), 24: _counts(CAT, 32.0),
                           15: _counts(THR2, 18.0)})
    return c


def turn(R, rpm):
    g = R.bus.engine; g.wheel.set(60, 2, CAMS); g.rpm(rpm)


class Pull:
    """DensoPull on emulated time, 10 ms steps; starts its pull at once, `ramp` s from 2000 to 6500"""
    def __init__(self, R, ramp, idle=750.0):
        self.R = R; self.c = R.car; self.idle = idle; self.ramp = ramp; self.t0 = None; self.last = None
        self.thr = 5.0; self.g = 0.0; self.rpm = idle; self.pedal = 15.0; self.kmh = 0.0
        A = self.c.board.analog; A[10] = 2976; A[25] = _counts(AMB, 20.0); A[2] = _counts(IAT, 30.0)

    def __call__(self):
        now = self.c.cpu.icount / HZ
        if self.t0 is None: self.t0 = now
        if self.last is not None and now - self.last < 0.01: return
        dt = 0.0 if self.last is None else now - self.last; self.last = now
        t = now - self.t0; end = 1.0 + self.ramp; wot = t < end
        if t < 1.0: rpm = self.idle + (2000 - self.idle) * t
        elif t < end: rpm = 2000 + 4500 * (t - 1.0) / self.ramp
        elif t < end + 1: rpm = 6500 - (6500 - self.idle) * (t - end)
        else: rpm = self.idle
        k = lambda tau: 1.0 if dt <= 0 else min(1.0, dt / tau)
        s = lambda x: max(0.0, min(1.0, x))
        tgt = struct.unpack('>f', self.c.ram(TARGET[self.R.build], 4))[0]
        tgt = max(0.0, min(100.0, tgt)) if tgt == tgt else 15.0
        self.thr += ((100.0 if wot else tgt) - self.thr) * k(0.08)
        gt = 95.0 * s((rpm - 1800) / 1500.0) - 12.0 * s((rpm - 4800) / 1700.0) if wot else 0.0
        self.g += (gt - self.g) * k(0.4 if gt > self.g else 0.25)
        boost = 100.0 + self.g; mp = 35.0 + (boost - 39.0) * s((self.thr - 5.0) / 35.0); tc = 32.0 + 0.18 * self.g
        maf = 2.95e-3 * rpm / 120.0 * mp * 1000.0 / (287.0 * (tc + 273.15)) * 900.0
        bus = self.c.chip.bus
        if abs(rpm - self.rpm) >= 10 or (rpm == self.idle and self.rpm != self.idle): self.rpm = rpm; bus.engine.rpm(rpm)
        A = self.c.board.analog
        A[0] = _counts(THR, max(3.94, self.thr)); A[15] = _counts(THR2, 15.0 + 0.7 * self.thr); A[4] = _counts(MAP, mp)
        A[23] = _counts(BOOST, boost); A[5] = _counts(MAF, maf); A[24] = _counts(CAT, tc)
        self.pedal += ((85.0 if wot else 15.0) - self.pedal) * k(0.1)
        self.kmh += ((rpm / 36.0 if t < end + 1 else 0.0) - self.kmh) * k(0.5)
        bus.atuf.pwm[9] = (100.0, 1.0 - self.pedal / 100.0)
        p = int(self.pedal * 10); v = int(self.kmh * 100)
        if len(bus.rcan.rx[0]) < 4: bus.rcan.rx[0].append((0x020, 0, bytes([0, 0, p >> 8 & 3, p & 0xFF, 0, 0, 0, 0])))
        if len(bus.rcan.rx[1]) < 4: bus.rcan.rx[1].append((0x148, 0, bytes([0, 0, 0, 0, 0, 0, v >> 8 & 0xFF, v & 0xFF])))


def s_off(R):
    R.make(False); R.ms(4000 * R.scale)


def s_idle(R):
    warm(R); R.ms(2000); turn(R, 750); R.ms(25000 * R.scale)


def s_pull(R):
    warm(R); R.ms(2000); turn(R, 750); R.ms(1000)
    ramp = 12.0 * R.scale; R.ms((ramp + 3.0) * 1000, Pull(R, ramp))


class Tester:
    """a deterministic ISO-TP tester on 7E0 / 7DF -> 7E8"""
    def __init__(self, R): self.R = R

    def ask(self, dst, req, fc=(0, 0), wait=400):
        R = self.R; send = R.car.bus.send
        R.act('ask', dst, req.hex())
        rest = b''; sn = 1; gap = 0; nextcf = None; data = b''; total = None; block = 0; idle = 0
        if len(req) <= 7: send(dst, (bytes([len(req)]) + req).ljust(8, b'\0'), 0)
        else: send(dst, bytes([0x10 | len(req) >> 8, len(req) & 0xFF]) + req[:6], 0); rest = req[6:]
        while idle < wait:
            R.ms(1); idle += 1; now = R.car.cpu.icount
            for _, ch, ident, ext, d in R.fresh:
                if ch or ident != 0x7E8 or not d: continue
                idle = 0; k = d[0] >> 4
                if k == 3 and d[0] & 15 == 0 and rest: gap = max(1, d[2] if d[2] < 0x80 else 1) * MS; nextcf = now
                elif k == 0:
                    a = d[1:1 + (d[0] & 15)]
                    if len(a) >= 3 and a[0] == 0x7F and a[2] == 0x78: continue
                    data = a; total = len(a)
                elif k == 1:
                    total = (d[0] & 15) << 8 | d[1]; data = d[2:]; block = 0
                    send(0x7E0, bytes([0x30, fc[0], fc[1], 0, 0, 0, 0, 0]), 0)
                elif k == 2:
                    data += d[1:]; block += 1
                    if fc[0] and block == fc[0] and len(data) < total:
                        block = 0; send(0x7E0, bytes([0x30, fc[0], fc[1], 0, 0, 0, 0, 0]), 0)
            if rest and nextcf is not None and now >= nextcf:
                send(dst, (bytes([0x20 | sn & 15]) + rest[:7]).ljust(8, b'\0'), 0); rest = rest[7:]; sn += 1; nextcf = now + gap
            if total is not None and len(data) >= total: data = data[:total]; break
        R.act('answer', data.hex()); R.car.answers.append((req.hex(), data.hex()))
        return data


def s_diag(R):
    c = warm(R); c.answers = []; R.ms(2000); T = Tester(R); h = bytes.fromhex
    def rounds():
        T.ask(0x7E0, h('3E00')); T.ask(0x7E0, h('22F190')); T.ask(0x7E0, h('22F190'), fc=(1, 5))
        T.ask(0x7E0, h('22F194')); T.ask(0x7DF, h('010C')); T.ask(0x7DF, h('0100')); T.ask(0x7DF, h('0902'))
        T.ask(0x7E0, h('22F190F194F18C'))                      # 7 bytes: still a single frame
        T.ask(0x7E0, h('22F190F194F18CF195'), fc=(2, 1))       # multi-frame request, blocks of 2 back
        T.ask(0x7E0, h('1902FF'), fc=(0, 0)); T.ask(0x7DF, h('03')); T.ask(0x7E0, h('3E80'), wait=30)
        T.ask(0x7E0, h('22FFFF')); T.ask(0x7DF, h('010C05'))
    rounds(); turn(R, 900); R.ms(300)
    for _ in range(max(1, int(round(5 * R.scale)))): rounds()
    R.head['answers'] = c.answers


CAN_IDS = [(0, 0x020), (1, 0x148)]                             # only inputs known to be pedal 2 / vehicle speed


def random_input(R):
    """one random change of the outside world"""
    g = R.rng; b = R.bus; bd = R.car.board; k = g.randrange(11)
    if k == 0: r = g.choice((0, 0, 60, 300, 750, 1500, 3000, 6500, 7900.5)); b.engine.rpm(r); R.act('rpm', r)
    elif k == 1: r = g.uniform(100, 7000); b.engine.rpm(r); R.act('rpm', r)
    elif k in (2, 3, 4):
        n = g.choice(list(range(28)) + list(range(40, 49))); v = g.randrange(4096); bd.analog[n] = v; R.act('an', n, v)
    elif k in (5, 6):
        p = 'P%s%d' % (g.choice('ABCDEFGHJKL'), g.randrange(16)); v = g.randrange(2)
        if p == 'PG8': v = 1                                   # ignition stays on
        bd.set_pin(p, v); R.act('pin', p, v)
    elif k == 7:
        v = (g.choice((0.0, 37.5, 100.0, 1000.0, 3000.0)), g.random()); n = g.choice((9, 13)); b.atuf.pwm[n] = v; R.act('pwm', n, v)
    elif k in (8, 9):
        ch, i = g.choice(CAN_IDS); e = int(g.random() < 0.1); d = bytes(g.randrange(256) for _ in range(g.choice((8, 8, 8, 5, 0))))
        if len(b.rcan.rx[ch]) < 6: b.rcan.rx[ch].append((i, e, d)); R.act('can', ch, i, e, d.hex())
    else:
        d = g.choice(('023E00', '0322F194', '02010C', '0322F190', '3000000000')); R.car.bus.send(0x7E0, bytes.fromhex(d).ljust(8, b'\0'), 0); R.act('uds', d)


def random_size(g, hi=2_000_000):
    return int(math.exp(g.uniform(0, math.log(hi)))) if g.random() < 0.7 else g.choice((1, 2, 3, 4, 5, 4095, 4096, 4097, 8192, 160000, 160001))


def timed_pins(g, n, lo, hi):
    out = []
    for _ in range(n):
        p = g.choice([x + str(i) for x in 'ABCDEFHJKL' for i in range(16)])
        out += ['--pin-at', 'P%s=%d@%d' % (p, g.randrange(2), int(g.uniform(lo, hi)))]
    return out


def s_odd(R):
    """odd Chip.run sizes from the first instruction on, the outside world changing between them"""
    g = R.rng; end = int(30 * HZ * R.scale)
    c = warm(R, timed_pins(g, 200, 0, end)); started = False
    while c.cpu.icount < end:
        n = random_size(g); R.act('run', n); R.step(n)
        if not started and c.cpu.icount > 1.5 * HZ: started = True; turn(R, 750)
        if started and g.random() < 0.35: random_input(R)


# peripheral registers for poke (start, end, weight). Not here: the DMAC (dma_op, bounded transfers), the flash
# controller's command area (eep_op, whole commands only).
POKE = [(0xFFFE0000, 0xFFFE0008, 1), (0xFFFE0800, 0xFFFE0840, 3), (0xFFFE0C00, 0xFFFE0C40, 3), (0xFFFE3800, 0xFFFE3920, 2),
        (0xFFFEC000, 0xFFFEC030, 5), (0xFFFFA800, 0xFFFFA920, 2), (0xFFFFB000, 0xFFFFB020, 3), (0xFFFFB800, 0xFFFFB820, 4),
        (0xFFFFC000, 0xFFFFC020, 2), (0xFFFFC800, 0xFFFFC8B0, 2), (0xFFFFD000, 0xFFFFD060, 5), (0xFFFFD100, 0xFFFFD500, 3),
        (0xFFFFD800, 0xFFFFD860, 5), (0xFFFFD900, 0xFFFFDD00, 3), (0xFFFFE800, 0xFFFFE880, 4), (0xFFFFEC00, 0xFFFFEC60, 4),
        (0xFFFFF000, 0xFFFFF004, 3), (0xFFFFF100, 0xFFFFF108, 3), (0xFFFFF200, 0xFFFFF240, 6), (0xFFFFF300, 0xFFFFF360, 8),
        (0xFFFFF400, 0xFFFFF4E0, 8), (0xFFFFF500, 0xFFFFF560, 5), (0xFFFFF700, 0xFFFFF704, 1), (0xFFFFF800, 0xFFFFF980, 8),
        (0xFFFFFA00, 0xFFFFFA40, 1), (0xFFFFFA80, 0xFFFFFD00, 5), (0xFFFFFE00, 0xFFFFFEE0, 6), (0xFFFF8000, 0xFFFF8100, 1)]


# registers whose pokes soon stop the program (interrupts it has no handler for, its tick, its SPI and CAN
# driver): written only in the second half of a round, so the first half runs with a live program
WILD = set(range(0xFFFE0800, 0xFFFE0C40)) | set(range(0xFFFEC000, 0xFFFEC030)) | {0xFFFFF209, 0xFFFFF307, 0xFFFFE800, 0xFFFFEC00} | \
       {0xFFFFF441 + 0x20 * n for n in range(5)} | {0xFFFFF802 + 0x40 * n for n in range(6)} | set(range(0xFFFFB800, 0xFFFFB820)) | \
       {0xFFFFFA81 + 0x20 * n for n in range(20)} | {0xFFFFFE80 + 0x10 * n for n in range(6)} | \
       {b + o for b in (0xFFFFD000, 0xFFFFD800) for o in (0, 1, 0xA, 0xB, 0x50, 0x51, 0x52, 0x53)}


class Poker:
    def __init__(self, R):
        self.R = R; self.g = R.rng; self.b = R.bus; self.restore = []
        self.w = [r[2] for r in POKE]; self.wild = False
        m = bytes(self.b.ram); runs = []; i = 0                # a stretch of RAM the program leaves at 0, for the DMA to write
        while i < len(m):
            j = i
            while j < len(m) and not m[j]: j += 1
            runs.append((j - i, -i)); i = j + 1
        n, i = max(runs); self.dst = (RAM0 - i + n // 2 - 256) & ~15; R.act('dma area', self.dst, n)

    def rd(self, a, n):
        try: v = int(self.b._rd(a, n))
        except Exception: v = 'raised'
        self.R.act('rd', '%08X' % a, n, v); return v

    def wr(self, a, n, v):
        try: self.b._wr(a, n, v); r = ''
        except Exception: r = 'raised'
        self.R.act('wr', '%08X' % a, n, v, r)

    def addr(self):
        lo, hi, _ = self.g.choices(POKE, self.w)[0]; n = self.g.choice((1, 2, 2, 4, 4))
        return self.g.randrange(lo, hi, n), n

    def value(self, n):
        g = self.g; m = (1 << 8 * n) - 1
        return g.choice((0, m, 1 << g.randrange(8 * n), m ^ 1 << g.randrange(8 * n), g.randrange(m + 1), g.randrange(m + 1), g.randrange(256)))

    def one(self):
        g = self.g; k = g.random()
        if k < 0.40: self.rd(*self.addr())
        elif k < 0.85:
            a, n = self.addr()
            while not self.wild and any(x in WILD for x in range(a, a + n)): a, n = self.addr()
            old = self.rd(a, n); self.wr(a, n, self.value(n))
            if g.random() < 0.5: self.rd(a, n)
            if g.random() < 0.8 and isinstance(old, int): self.restore.append((a, n, old))   # keep the program going
        elif k < 0.88: self.rd(g.randrange(0xFFFE1000, 0xFFFE1210, 4), 4)
        elif k < 0.93: self.dma_op()
        elif k < 0.97: self.eep_op()
        else: a = g.randrange(0x90000000, 0x90000100, 4); self.wr(a, 4, 5); self.rd(a, 4)
        while self.restore and g.random() < 0.5: self.wr(*self.restore.pop(0))

    def dma_op(self):
        """a transfer on a channel the program leaves alone (0-3, 7), into the unused RAM; the count is
        always set first (0 would mean 16 M units)"""
        g = self.g; n = g.choice((0, 1, 2, 3, 7, 7)); b = 0xFFFE1000 + 0x10 * n; w = lambda o, s, v: self.wr(b + o, s, v)
        w(0xC, 4, 0); cnt = g.randrange(1, 40); size = g.randrange(4); al = (1, 2, 4, 4)[size]
        src = g.choice((g.randrange(0, 0x1FF000), RAM0 + g.randrange(0, 0x1F000), self.dst, 0xFFFFE840, 0xFFFFF440)) & ~(al - 1)
        w(8, 4, cnt); w(0x108, 4, g.randrange(1, 40)); w(0, 4, src); w(4, 4, self.dst + 4 * al * g.randrange(8))
        w(0x100, 4, src); w(0x104, 4, self.dst)
        self.rd(b + 0x8C, 1); w(0x8C, 1, 0)                    # TE cleared
        tc = g.choice((0, 2, 2)) if n < 4 else g.choice((0, 1, 1, 2))
        if n >= 4: w(0x10C, 2, g.randrange(1, 20)); w(0x10E, 2, g.randrange(1, 20))
        v = tc << 30 | g.randrange(2) << 28 | (g.randrange(4) << 26 if n >= 4 else 0) | g.choice((0, 0, 0, 1)) << 24 | \
            g.randrange(3) << 14 | g.randrange(3) << 12 | g.choice((4, 4, 4, 0xC, 0xD, 8)) << 8 | size << 3 | 1
        w(0xC, 4, v)
        for o in (0, 4, 8, 0xC): self.rd(b + o, 4)
        self.rd(b + 0x8C, 1)
        if g.random() < 0.7: w(0xC, 4, v & ~1)

    def eep_op(self):
        """whole data-flash commands as the program sends them, plus FCU RAM"""
        g = self.g; E = 0x80100000; k = g.randrange(6); a = E + g.randrange(0, 0x20000, 128)
        if k == 0: x = 0x80FF8000 + g.randrange(0, 0x2000, 4); self.wr(x, 4, self.value(4)); self.rd(x & ~3, 2); return
        if k == 1: self.rd(E + g.randrange(0, 0x20000, 4), 4); self.rd(0xFFFFA900, 2); return
        self.R.step(2000)                                      # the program's own command, if any, is over
        self.wr(0xFFFFA902, 2, 0xAA00); self.wr(0xFFFFA902, 2, 0xAA80); self.rd(0xFFFFA902, 2)
        if k in (2, 3):
            n = g.choice((4, 64)); self.wr(E, 1, 0xE8); self.wr(E, 1, n)
            for i in range(n): self.wr(a + 2 * i, 2, g.randrange(0x10000))
            self.wr(E, 1, 0xD0)
        elif k == 4: self.wr(a, 1, 0x20); self.wr(a, 1, 0xD0)
        else:
            self.wr(0xFFFFA802, 1, 0x10); self.wr(0xFFFFA91A, 2, g.choice((1, 0, 8, 0x100)))
            self.wr(a, 1, 0x71); self.wr(a, 1, 0xD0)
        self.rd(0xFFFFA900, 1); self.R.step(1000); self.rd(0xFFFFA900, 1); self.rd(0xFFFFA91E, 2)
        self.rd(a, 4); self.wr(0xFFFFA902, 2, 0xAA00)


def s_poke(R):
    """rounds, each on a freshly booted car: 0.8 s of normal running, then pokes. An interrupt the program
    has no handler for ends in its panic loop (interrupts off): 200 steps later the next round starts."""
    g = R.rng; rounds = max(1, int(round(20 * R.scale)))
    for q in range(rounds):
        warm(R); R.ms(700); turn(R, 2000); R.ms(100); P = Poker(R); c = R.car; last = c.cpu.icount; total = dead = 0
        for i in range(2000):
            P.wild = i > 1000
            for _ in range(g.choice((1, 1, 2, 4))): P.one()
            if g.random() < 0.05: random_input(R)
            n = random_size(g, 100_000); R.act('run', n); R.step(n)
            t = sum(R.bus.intc.taken.values())
            if t != total: total = t; last = c.cpu.icount; dead = 0
            elif c.cpu.icount - last > 4 * MS: dead += 1
            if dead > 200: break
        R.head.setdefault('poke_rounds', []).append((i + 1, total, int(c.cpu.last_vec), '%X' % c.cpu.pc))
        if q < rounds - 1: R.end_records('round%d ' % (q + 1))


SCEN = {'off': s_off, 'idle': s_idle, 'pull': s_pull, 'diag': s_diag, 'odd': s_odd, 'poke': s_poke}


def record(a):
    R = Rec(a.src, a.build, a.scenario, a.every, a.seed, a.scale, a.dump_at, a.max_cp, a.dll, a.hw); err = None
    try: SCEN[a.scenario](R)
    except Stop: pass
    except Exception: err = traceback.format_exc()
    check_src(R.src)
    R.finish(a.out, err)
    print('%s %s [%s]: %d checkpoints, %.3f emulated s, %.1f s wall, %.3f x real time%s' % (
        a.build, a.scenario, R.head.get('ran'), len(R.rows), R.spent / HZ, R.wall, R.spent / HZ / (R.wall or 1), '\n' + err if err else ''))
    return 2 if err else 0


# ------------------------------------------------------------------ comparing
def load(fn): return pickle.loads(zlib.decompress(open(fn, 'rb').read()))


def width(d): return 8 * (1 + len(d['names']))


def flat_diff(x, y, path, out):
    """(path, a, b) for every differing leaf"""
    if x == y and type(x) is type(y): return
    if isinstance(x, dict) and isinstance(y, dict):
        for k in sorted(set(x) | set(y), key=repr):
            flat_diff(x.get(k, MISSING), y.get(k, MISSING), '%s[%s]' % (path, show(k)) if path.count('.') else '%s.%s' % (path, k), out)
    elif isinstance(x, list) and isinstance(y, list):
        for i in range(min(len(x), len(y))): flat_diff(x[i], y[i], '%s[%d]' % (path, i), out)
        if len(x) != len(y): out.append((path + ' length', len(x), len(y)))
    elif isinstance(x, bytes) and isinstance(y, bytes) and len(x) == len(y) and len(x) >= 64:
        base = {'ram.ram': RAM0, 'fcu.eep': 0x80100000, 'fcu.fram': 0x80FF8000, 'rcan.mem[0]': 0xFFFFD000,
                'rcan.mem[1]': 0xFFFFD800}.get(path, 0)
        for i in range(0, len(x), 4):
            if x[i:i + 4] != y[i:i + 4]: out.append(('%s @%08X' % (path, base + i), x[i:i + 4].hex(), y[i:i + 4].hex()))
    elif x != y: out.append((path, x, y))


def show(v):
    if isinstance(v, tuple): return '(%s)' % ', '.join(show(i) for i in v)
    if isinstance(v, int) and abs(v) > 0xFFFF: return '%d=0x%X' % (v, v)
    s = v.hex() if isinstance(v, bytes) else str(v)
    return s if len(s) < 200 else s[:200] + '...'


def lines(diffs, na, nb, limit=25):
    out = ['    %-34s %s: %s   %s: %s' % (p, na, show(x), nb, show(y)) for p, x, y in diffs[:limit]]
    if len(diffs) > limit: out.append('    ... and %d more' % (len(diffs) - limit))
    return out


def rec_cmd(h, src, out, *extra):
    return [sys.executable, os.path.abspath(__file__), 'record', '--src', src, '--build', h['build'], '--scenario', h['scenario'],
            '--every', str(h['every']), '--seed', str(h['seed']), '--scale', repr(h['scale']), '--out', out, *extra,
            *(['--dll', h['dll']] if h.get('dll') else []), *(['--hw', h['hw']] if h.get('hw') else [])]


def compare(fa, fb, na='A', nb='B', drill=True, ignore=()):
    """(0 equal / 1 different / 2 not comparable, [report lines])"""
    A, B = load(fa), load(fb); ha, hb = A['head'], B['head']
    for k in ('version', 'build', 'scenario', 'every', 'seed', 'scale'):
        if ha[k] != hb[k]: return 2, ['not comparable: %s is %r and %r' % (k, ha[k], hb[k])]
    if A['names'] != B['names']: return 2, ['not comparable: different field groups']
    w = width(A); n = min(A['n'], B['n']); ra, rb = A['rows'], B['rows']; names = ['icount'] + A['names']
    skip = [i for i, g in enumerate(names) if g in ignore]
    def cut(r):
        if not skip: return r
        b = bytearray(r)
        for i in skip: b[8 * i:8 * i + 8] = bytes(8)
        return bytes(b)
    if ra[:n * w] != rb[:n * w]:
        for k in range(n):
            x, y = ra[k * w:k * w + w], rb[k * w:k * w + w]
            if x == y or cut(x) == cut(y): continue
            bad = [g for i, g in enumerate(names) if x[8 * i:8 * i + 8] != y[8 * i:8 * i + 8] and i not in skip]
            ia, ib = struct.unpack_from('<Q', x)[0], struct.unpack_from('<Q', y)[0]
            out = ['first difference at checkpoint %d of %d, emulated time %.6f s (icount %s: %d, %s: %d); last equal checkpoint at %.6f s'
                   % (k, n, ia / HZ, na, ia, nb, ib, struct.unpack_from('<Q', ra, (k - 1) * w)[0] / HZ if k else 0),
                   '  groups that differ: ' + ' '.join(bad)]
            if drill: out += drill_down(A, B, fa, fb, k, na, nb, bad, w)
            return 1, out
    out = []
    if A['n'] != B['n']: out.append('different length: %s has %d checkpoints, %s has %d (equal up to there)' % (na, A['n'], nb, B['n']))
    for h, x in ((ha, na), (hb, nb)):
        if h.get('error'): out.append('%s stopped with an error:\n%s' % (x, h['error']))
    d = []
    for g in dict.fromkeys(list(A['final']) + list(B['final'])): flat_diff(A['final'].get(g, {}), B['final'].get(g, {}), g, d)
    if d: out += ['every checkpoint is equal, the end-of-run records differ (%d entries):' % len(d)] + lines(d, na, nb)
    if out: return 1, out
    return 0, ['equal: %d checkpoints, %.3f emulated s, end-of-run records equal' % (n, ha['emulated'])]


def drill_down(A, B, fa, fb, k, na, nb, bad, w):
    """name the fields: dumps already in the files, else run both sides again up to checkpoint k"""
    todo = []; got = [A if k in A['dumps'] else None, B if k in B['dumps'] else None]
    for i, (D, f) in enumerate(((A, fa), (B, fb))):
        if got[i]: continue
        src = D['head']['src']
        if not os.path.exists(os.path.join(src, 'sh7254.py')): return ['  (no field names: %s is not there any more)' % src]
        out = '%s.%d.dump%d' % (f, os.getpid(), i)
        todo.append((i, D, out, subprocess.Popen(rec_cmd(D['head'], src, out, '--dump-at', str(k)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)))
    notes = []
    for i, D, out, p in todo:
        text = p.communicate()[0].decode(errors='replace')
        if not os.path.exists(out): notes.append('  (field dump failed: %s)' % text[-600:]); continue
        N = load(out); os.remove(out); got[i] = N; nm = (na, nb)[i]
        if N['head']['hash'] != D['head']['hash']: notes.append('  note: the source files of %s changed since its recording' % nm)
        if N['rows'][:(k + 1) * w] != D['rows'][:(k + 1) * w]: notes.append('  note: %s did not repeat its own recording (source changed, or NOT DETERMINISTIC)' % nm)
    if not all(got): return notes
    x, y = got[0]['dumps'].get(k), got[1]['dumps'].get(k)
    if x is None or y is None: return notes + ['  (a rerun ended before checkpoint %d)' % k]
    res = []
    for g in bad:
        d = []; flat_diff(x.get(g, {}), y.get(g, {}), g, d)
        if d: res += ['  %s:' % g] + lines(d, na, nb)
    acts = x['actions']['since_last']
    if acts: res += ['  done since the last checkpoint: ' + '; '.join(' '.join(map(str, a)) for a in acts[-12:])]
    return notes + (res or ['  (the reruns do not differ in these groups)'])


def do_all(a):
    ref_files = a.ref and not os.path.exists(os.path.join(a.ref, 'sh7254.py'))
    out = os.path.abspath(a.out or os.path.join(os.environ.get('TEMP', '.'), 'hw_compare_%d' % os.getpid())); os.makedirs(out, exist_ok=True)
    pairs = [(s, b) for s in a.scenarios.split(',') for b in a.builds.split(',')]
    for s, b in pairs:
        if s not in SCEN or b not in BUILDS: sys.exit('no such scenario / build: %s / %s' % (s, b))
    order = {s: i for i, s in enumerate(('pull', 'poke', 'odd', 'idle', 'diag', 'off'))}      # longest first
    work = []; files = {}
    for s, b in sorted(pairs, key=lambda p: order[p[0]]):
        h = dict(build=b, scenario=s, every=a.every, seed=a.seed, scale=a.scale)
        sides = [('src', a.src, os.path.join(out, 'src' if a.ref else '', '%s_%s.rec' % (b, s)))]
        if ref_files: files[b, s, 'ref'] = os.path.join(a.ref, '%s_%s.rec' % (b, s))
        elif a.ref: sides.append(('ref', a.ref, os.path.join(out, 'ref', '%s_%s.rec' % (b, s))))
        for side, src, f in sides:
            h = dict(h, dll=a.dll, hw=a.hw) if side == 'src' else dict(h, dll=None, hw=None)
            files[b, s, side] = f; os.makedirs(os.path.dirname(f), exist_ok=True)
            if os.path.exists(f): os.remove(f)
            work.append(((b, s, side), rec_cmd(h, src, f)))
    t0 = time.time(); live = {}; fails = {}
    while work or live:
        while work and len(live) < a.jobs:
            k, cmd = work.pop(0); lf = open(files[k] + '.log', 'w+b')
            live[k] = (subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT), lf, time.time())
        time.sleep(0.2)
        for k, (p, lf, t) in list(live.items()):
            if p.poll() is None and time.time() - t < a.timeout: continue
            if p.poll() is None: p.kill(); p.wait(); fails[k] = 'stopped after %d s (--timeout)' % a.timeout
            lf.seek(0); text = lf.read().decode(errors='replace').strip(); lf.close(); del live[k]
            if p.returncode and k not in fails: fails[k] = text[-1500:]
            print('[%5.0f s] %s %s' % (time.time() - t0, k[2], text.splitlines()[0] if text else '?'), flush=True)
            if k not in fails: os.remove(files[k] + '.log')
    rc = 0; table = []; reports = []
    for s, b in pairs:
        fs, fr = files[b, s, 'src'], files.get((b, s, 'ref'))
        speed = lambda f: '%.3f' % (load(f)['head']['emulated'] / (load(f)['head']['wall'] or 1)) if f and os.path.exists(f) else '-'
        why = [fails[k] for k in ((b, s, 'src'), (b, s, 'ref')) if k in fails]
        if not a.ref: r = 2 if why else 0; res = 'FAILED' if r else 'recorded'
        elif not (os.path.exists(fs) and fr and os.path.exists(fr)): r = 2; res = 'FAILED'; why = why or ['no recording ' + str(fr)]
        else:
            r, why = compare(fs, fr, 'src', 'ref', True, a.ignore.split(','))
            res = ('pass', 'DIFFERENT', 'FAILED')[r]
        rc = max(rc, r); d = load(fs) if os.path.exists(fs) else None
        table.append('%-6s %-5s %-10s %7s %8s %8s %8s' % (s, b, res, d['n'] if d else '-', '%.2f' % d['head']['emulated'] if d else '-', speed(fs), speed(fr)))
        if r: reports.append('--- %s %s\n%s' % (s, b, '\n'.join(why)))
    print('\n%-6s %-5s %-10s %7s %8s %8s %8s' % ('scen', 'build', 'result', 'checks', 'emul s', 'src x', 'ref x'))
    print('\n'.join(table)); print('\n'.join(reports)); print('%.0f s; recordings in %s' % (time.time() - t0, out))
    return rc


def inventory(a):
    """attributes of the models that neither GROUPS nor FINAL reads and NOT_STATE does not excuse"""
    R = Rec(a.src, 'e3', 'off'); warm(R); R.ms(5); turn(R, 750); R.ms(5); n = 0; seen = {}
    for g, path, fields in GROUPS + FINAL: seen.setdefault(path, set()).update(f.partition(':')[0] for f in fields.split())
    for path, names in seen.items():
        o = resolve(R.car, path)
        have = {k for k, *_ in getattr(type(o), '_fields_', [])} | set(getattr(o, '__dict__', ()))
        extra = sorted(have - names - NOT_STATE); gone = sorted(f for f in names if not hasattr(o, f))
        if path in ('cpu', 'bus'): extra = []
        if extra or gone: n += 1; print('%-24s not compared: %s%s' % (path, ' '.join(extra) or '-', '   MISSING: ' + ' '.join(gone) if gone else ''))
    print('%d models with something to look at' % n); return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q = p.add_subparsers(dest='cmd', required=True)
    def common(s):
        s.add_argument('--every', type=int, default=MS); s.add_argument('--seed', type=int, default=1); s.add_argument('--scale', type=float, default=1.0)
        s.add_argument('--dll', help='core DLL in the --src folder (default: the one the folder loads by itself)')
        s.add_argument('--hw', choices=('c', 'py'), help='peripherals of --src (sets DENSO_HW; default: the folder\'s own default)')
    s = q.add_parser('record'); common(s); s.add_argument('--src', required=True); s.add_argument('--build', choices=BUILDS, required=True)
    s.add_argument('--scenario', choices=list(SCEN), required=True); s.add_argument('--out', required=True)
    s.add_argument('--dump-at', type=int, help='keep all field values at checkpoints K-1 and K, stop there')
    s.add_argument('--max-cp', type=int, help='stop after so many checkpoints')
    s = q.add_parser('compare'); s.add_argument('a'); s.add_argument('b'); s.add_argument('--no-drill', action='store_true')
    s.add_argument('--ignore', default='', help='field groups to leave out, e.g. cpu_slot')
    s = q.add_parser('all'); common(s); s.add_argument('--src', required=True); s.add_argument('--ref')
    s.add_argument('--out'); s.add_argument('--jobs', type=int, default=6); s.add_argument('--builds', default=','.join(BUILDS))
    s.add_argument('--scenarios', default=','.join(SCEN)); s.add_argument('--timeout', type=float, default=3600); s.add_argument('--ignore', default='')
    s = q.add_parser('inventory'); s.add_argument('--src', required=True)
    a = p.parse_args()
    if a.cmd == 'compare':
        r, why = compare(a.a, a.b, drill=not a.no_drill, ignore=a.ignore.split(',')); print('\n'.join(why)); return r
    return {'record': record, 'all': do_all, 'inventory': inventory}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
