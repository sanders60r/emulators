"""Simple mean-value engine model for the virtual 50GPHJ (B5254T4, 2.52 l, K24 turbo).

Per bench step (20k instructions, ~1.5 ms at ME7_SPI=3):
  - manifold pressure ps solves  throttle flow(pvdk, ps, angle) = cylinder flow(ps, rpm)
  - boost pvdk follows a turbo target set by rpm, airflow and wastegate duty (ldtvm), with lag
  - the MAF ADC (ch0) is servoed until the ECU's own mshfm_w equals the model airflow
  - the boost sensor (second analog bank word 10) carries pvdk
Everything is deliberately simple: it is there so the ECU sees a plausible, self-consistent
engine, not to predict a real car's power."""
import math
from carsim import R, B, S16

DISP = 2.521e-3          # m^3
TIN = 303.0              # K, charge temperature
PAMB = 1013.0            # mbar
AMAX = math.pi * 0.0335 ** 2   # 67 mm throttle bore
CD = 0.75
RGAS = 287.0
STEP_S = 20000 * 3 / 40e6     # seconds per bench step at SPI 3, 40 MHz
# Engine.dt is the same step at the software's own clock (Car chunks of 20000 instructions at
# ~3 states each): 2.5 ms on the 24 MHz ME7.0 builds (20FWHJ), where STEP_S ran every filter,
# lag and the vehicle 1.67 x too slow

def psi(pr):
    """compressible flow function for air (k = 1.4), pr = downstream / upstream"""
    k = 1.4; prc = (2 / (k + 1)) ** (k / (k - 1))
    pr = min(1.0, max(pr, prc))    # clamp to [choke, 1]; pr>1 (overpressure) yields 0 flow, not a math-domain crash
    return math.sqrt(2 * k / (k - 1) * (pr ** (2 / k) - pr ** ((k + 1) / k)))

def interp(x, X, Y):
    if x <= X[0]: return Y[0]
    for i in range(1, len(X)):
        if x <= X[i]: return Y[i - 1] + (Y[i] - Y[i - 1]) * (x - X[i - 1]) / (X[i] - X[i - 1])
    return Y[-1]

_KF = {}
def find_kfmsnwdk(f):
    """The ECU's throttle flow map, found by shape (header nx, ny; angle axis from 0 rising past
    30000; rpm axis rising, last point 0x1800..0x8000; last rpm column rising from 0 to
    3000..40000). Returns (angle axis, last rpm column) or None."""
    import struct
    if not f: return None
    k = hash(f[0x10000:0x20000])
    if k in _KF: return _KF[k]
    out = None
    for a in range(0x10000, min(len(f), 0x20000) - 64, 2):
        nx, ny = struct.unpack_from('<2H', f, a)
        if not (8 <= nx <= 20 and 4 <= ny <= 10): continue
        X = struct.unpack_from('<%dH' % nx, f, a + 4); Y = struct.unpack_from('<%dH' % ny, f, a + 4 + 2 * nx)
        if X[0] != 0 or any(X[i] >= X[i + 1] for i in range(nx - 1)) or X[-1] < 30000: continue
        if any(Y[i] >= Y[i + 1] for i in range(ny - 1)) or not 0x1800 <= Y[-1] <= 0x8000 or Y[0] < 0x200: continue
        d = struct.unpack_from('<%dH' % (nx * ny), f, a + 4 + 2 * nx + 2 * ny)
        last = [d[i * ny + ny - 1] for i in range(nx)]
        if last[0] != 0 or any(last[i] > last[i + 1] for i in range(nx - 1)) or not 3000 < last[-1] < 40000: continue
        out = (X, last); break
    if out is None:
        # 2003-04 builds (50Q*, 40L*): the map's first point is not 0 (31 on 50QFHJ) and the last
        # column can dip at the top, so the shape rule above misses it and these builds ran on the
        # cos() blade (0.55-0.7 of the map's flow: throttle-model adaptation at its 0.85 floor ->
        # ECM-130A). Found through its call instead: MOV R12,#map; MOV R13,mem; MOV R14,mem; CALLS;
        # the last column as its running maximum.
        import re
        for m in re.finditer(rb'\xE6\xFC(..)\xF2\xFD..\xF2\xFE..\xDA', f, re.S):
            a = 0x14000 | (struct.unpack_from('<H', f, m.start() + 2)[0] & 0x3FFF)
            if a + 4 > len(f): continue
            nx, ny = struct.unpack_from('<2H', f, a)
            if not (8 <= nx <= 20 and 4 <= ny <= 10): continue
            X = struct.unpack_from('<%dH' % nx, f, a + 4); Y = struct.unpack_from('<%dH' % ny, f, a + 4 + 2 * nx)
            if X[0] != 0 or X[-1] < 30000 or any(X[i] >= X[i + 1] for i in range(nx - 1)) \
                    or any(Y[i] >= Y[i + 1] for i in range(ny - 1)): continue
            d = struct.unpack_from('<%dH' % (nx * ny), f, a + 4 + 2 * nx + 2 * ny)
            last = [d[i * ny + ny - 1] for i in range(nx)]
            if not 3000 < max(last) < 40000: continue
            col = []; mx = 0
            for v in last: mx = max(mx, v); col.append(mx)
            out = (X, col); break
    if out is None:
        # 20FWHJ US S60 T5 calibration: the same map at the same place (0x141B6, called from
        # 0x6A1B8 with the ECU's throttle angle) but its first angle point is 983, not 0. Third pass,
        # so every build found above keeps its map.
        import re
        for m in re.finditer(rb'\xE6\xFC(..)\xF2\xFD..\xF2\xFE..\xDA', f, re.S):
            a = 0x14000 | (struct.unpack_from('<H', f, m.start() + 2)[0] & 0x3FFF)
            if a + 4 > len(f): continue
            nx, ny = struct.unpack_from('<2H', f, a)
            if not (8 <= nx <= 20 and 4 <= ny <= 10): continue
            X = struct.unpack_from('<%dH' % nx, f, a + 4); Y = struct.unpack_from('<%dH' % ny, f, a + 4 + 2 * nx)
            if not 0 < X[0] < 2000 or X[-1] < 30000 or any(X[i] >= X[i + 1] for i in range(nx - 1)) \
                    or any(Y[i] >= Y[i + 1] for i in range(ny - 1)): continue
            d = struct.unpack_from('<%dH' % (nx * ny), f, a + 4 + 2 * nx + 2 * ny)
            last = [d[i * ny + ny - 1] for i in range(nx)]
            if not 3000 < max(last) < 40000: continue
            col = []; mx = 0
            for v in last: mx = max(mx, v); col.append(mx)
            out = ((0,) + X, [0] + col); break
    _KF[k] = out
    return out

_PL = {}
def find_post_load(f):
    """(image word, mask) of the rear sensor's Ri load output, or None (see Engine.post_loaded)."""
    import re
    if not f: return None
    k = hash(f[0x60000:0x80000])
    if k in _PL: return _PL[k]
    out = None
    for m in re.finditer(rb'\x4a(.)\1\x92', f, re.S):
        b = m.group(1)
        n = re.search(rb'\x9a' + re.escape(b) + rb'.\x20\xe6\xf4(..)\x74\xf4(..)', f, re.S)
        if n:
            out = (int.from_bytes(n.group(2), 'little'), int.from_bytes(n.group(1), 'little')); break
    if out is None:
        # Z5 / Z6 / Z8Z / 50GMHJ / 60GPHJ: the BMOV copies between different bit numbers (Z5
        # FD30.5 -> FD30.12), so the rule above misses it and RINH_W stayed at 0-5 (rear heater
        # check SFPHSH, O2-heater readiness). JNB bit; MOV R4,img; OR R4,#mask, where bit is the
        # destination of some BMOV (same byte offset, same bit number); one hit only.
        hits = []
        for n in re.finditer(rb'\x9a(.).(.)\xe6\xf4(..)\x74\xf4(.\xfd)', f, re.S):
            if n.start() % 2 or f[n.start() + 3] & 0xF: continue
            off, q = f[n.start() + 1], f[n.start() + 3] >> 4
            if any(m.start() % 2 == 0 and f[m.start() + 3] & 0xF == q
                   for m in re.finditer(rb'\x4a.' + re.escape(bytes([off])) + rb'.', f, re.S)):
                hits.append((int.from_bytes(n.group(4), 'little'), int.from_bytes(n.group(3), 'little')))
        if len(set(hits)) == 1: out = hits[0]
    _PL[k] = out
    return out

class Canister:
    """Charcoal canister: vapour in grams. The purge gas carries vapour at a mass fraction that
    rises with the load (`CMAX` when full); the tank keeps feeding it at `gen` g/h. Defaults: a
    third full, as after a short drive; `Canister(g=CAP)` is the state after a refuel."""
    CAP, CMAX = 120.0, 0.55
    def __init__(self, g=40.0, gen=12.0):
        self.g = g; self.gen = gen
    def conc(self):
        return self.CMAX * max(0.0, min(1.0, self.g / self.CAP))
    def step(self, dt, purge_kgh, coolant_c=90.0):
        out = self.conc() * purge_kgh * 1000.0            # g/h of fuel vapour drawn into the engine
        self.g = max(0.0, min(self.CAP, self.g + (self.gen - out) * dt / 3600.0))


class Catalyst:
    """Three-way catalyst as an oxygen store (16 Dec). Lean exhaust fills it with the excess O2
    (0.232 x air x (1 - 1/lambda)), rich exhaust empties it. Part of the excess slips through
    unconverted, more the nearer the store is to full (lean) or empty (rich): fill^5 / (1-fill)^5,
    so the gas behind it follows the front lambda's mean drift but not its ripple. A small bias
    by the fill level on top (a fuller store reads leaner: the rear sensor sits low). Full or
    empty: the front lambda breaks through. `osc` grams of O2 (a sound 2.5 l cat ~0.3 g warm;
    an aged one that should fail the ECU's catalyst test ~0.03 g). Starts half full."""
    SLIP = 5
    def __init__(self, osc=0.3):
        self.osc = osc; self.o2 = osc / 2
    def fill(self):
        return self.o2 / self.osc if self.osc > 0 else 0.5
    def step(self, dt, lam, mdot_kgh):
        if lam >= 3.0:                                   # no combustion (air): the store fills
            self.o2 = self.osc; return lam
        f = self.fill()
        slip = f ** self.SLIP if lam > 1.0 else (1.0 - f) ** self.SLIP
        flow = 0.232 * mdot_kgh / 3.6 * (1.0 - 1.0 / lam) * (1.0 - slip)   # g/s stored (neg = rich)
        o2 = self.o2 + flow * dt
        brk = 0.0
        if o2 > self.osc: brk, o2 = (o2 - self.osc) / max(1e-9, abs(flow * dt)), self.osc
        elif o2 < 0.0: brk, o2 = (-o2) / max(1e-9, abs(flow * dt)), 0.0
        self.o2 = o2
        f = self.fill()
        inner = 1.0 + 0.004 * (f - 0.5) * 2 + (lam - 1.0) * slip
        return inner + (lam - inner) * min(1.0, brk)


class Engine:
    BMAX = 1.4           # bar at 100 % wastegate duty: the S60 R's K24, the most any software gets
    def __init__(self, car, ve=0.88, boost_max=None, tau_turbo=0.35, fade=0.12):
        # boost_max None: sized to this software's own boost request (`size_turbo`), at most BMAX.
        # The 2003-2004 low-boost builds (40LRHJ ~1.7 bar absolute) otherwise overboost on the
        # S60 R turbo and set SFPLDO. tunecheck passes an explicit value.
        self.auto = boost_max is None
        self.c = car; self.ve = ve; self.bmax = self.BMAX if self.auto else boost_max
        self.tau = tau_turbo; self.fade = fade; self.pl_max = 0.0
        self.pvdk = PAMB; self.ps = 400.0; self.mdot = 0.0; self.maf = 0x0C0
        self.rpm = 0.0
        self.lam = 1.0; self.lsu = 330.0; self.fuel_err = 1.0; self.trim = 0.0; self.burning = False
        self.purge_kgh = 0.0; self.can = Canister(); self.cat = Catalyst()

    # Throttle body flow (16 Dec, round 2). The blade's flow follows the ECU's own throttle
    # flow map when the build has one (KFMSNWDK: 50GPHJ 0x16678, 16 angles x 6 rpm, unthrottled
    # flow in 0.1 kg/h at 1013 mbar / 273 K over the angle in 1/655.36 %; 0xAC68A). The
    # bench uses its last rpm column (the pure blade; the lower columns are the ECU's rpm limit,
    # which the cylinder model gives by itself). Angle: WDKBA_W (0xF45E) = 5.3 x (raw - WDK0),
    # map x = 16 x WDKBA_W; WDK0 = STOP + 3.5 is where the ECU reads 0 % with the default learn
    # values (the blade idles at raw 161.5..163.7; measured from the stop instead it gave 3-4 kg/h
    # extra idle air, idle 714 rpm with -10.5 deg spark). The older cos() blade flowed 0.55..0.7 of the map at part throttle: the ECU's
    # throttle model adaptation (FKPVDK_W, FKPVDKG_W) ran to its 0.85 floor and SFPEGFE stored
    # 3203 in every drive at 60..90 km/h. Builds where no map is found keep the cos() blade.
    WDK_PER_RAW, WDK0 = 16 * 5.3, 3.5
    AREA_PER_KGH = 1.0 / (CD * 101300.0 / math.sqrt(RGAS * 273.0) * psi(0.3) * 3600.0)

    def _wdk_map(self):
        if not hasattr(self, '_wm'):
            self._wm = find_kfmsnwdk(getattr(self.c, 'f', None))
        return self._wm

    LEAK_KGH = 3.9

    def area(self):
        tb = self.c.tb
        m = self._wdk_map()
        if m:
            X, Y = m
            if hasattr(tb, 'angle_pct'):           # ETM builds: the angle the ECM reads (WDKBA, %)
                x = tb.angle_pct() * 655.36
            else:
                x = max(0.0, tb.pos - tb.STOP - self.WDK0) * self.WDK_PER_RAW
            kgh = interp(x, X, Y) * 0.1
            # + leak / idle air: 3.9 kg/h, the ECU's unlearnt leak adaptation MSNDKO. AMAX * 0.004
            # (~9.4 kg/h) pushed 40GMHJ's idle air over MLFKMSDK (20 kg/h), so the error went into
            # FKPVDKG, which ran to its 1.15 ceiling (SFPEGFE 3103 at 315 s).
            return (kgh + self.LEAK_KGH) * self.AREA_PER_KGH
        frac = max(0.0, min(1.0, (tb.pos - tb.STOP) / (tb.FULL - tb.STOP)))       # 0 = closed stop, 1 = wide open
        phi = frac * math.radians(82)
        return AMAX * (1 - math.cos(phi)) + AMAX * 0.004                 # + leak / idle air

    # Cylinder filling as the ECU models it (17 Dec, round 4). The ECU turns manifold pressure
    # into load with its own line rl = (ps - pirg) x fupsrl (FUPSRL_W x 0.3/65536 %/hPa, PIRG_W
    # /25.6 hPa: residual gas and the volumetric efficiency of this engine, both live values).
    # The bench used ve 0.88 through zero, which breathed ~1.6x more air per hPa: at idle the
    # bench manifold sat at 175 hPa where the ECU modelled 380, and at a full-load launch the
    # ECU's ps model (2.0 bar) ran above the boost sensor (1.26 bar), which 40GPHJ reports as a
    # leak before the throttle (SFPLKVDK). Where the PID table names both, the bench now fills
    # the cylinders by the ECU's line; load (%) -> kg/h by the ECU's own ratio MSHFM / (nmot x rl),
    # learnt while the engine runs steadily. Builds without them keep ve x ps.
    fups = None                          # (fupsrl %/hPa, pirg hPa, kg/h per rpm per %) or None
    def cyl_flow(self, ps, rpm):          # kg/s
        if self.fups is not None:
            f, pirg, k = self.fups
            return max(0.0, ps - pirg) * f * rpm * k / 3600.0
        return self.ve * DISP * rpm / 120.0 * (ps * 100.0) / (RGAS * TIN)

    def _fups_setup(self, car):
        import addrs
        sw = car.A.get('_software') or addrs.software_name(car.f)
        pid = addrs._pid(sw) if sw else {}
        a, b = pid.get('FUPSRL_W') or car.A.get('FUPSRL_W'), pid.get('PIRG_W') or car.A.get('PIRG_W')
        self._fup = (a, b, pid.get('RL_W')) if isinstance(a, int) and isinstance(b, int) and isinstance(pid.get('RL_W'), int) else None
        self._kums = None
        # the ECU's own ps model and boost pressure (PS_W, PVDKDS_W): _kums is learnt only while
        # the model is at or under the boost pressure, see fups_step
        q, v = pid.get('PS_W'), pid.get('PVDKDS_W')
        self._psv = (q, v) if isinstance(q, int) and isinstance(v, int) else None
        # Builds without FUPSRL_W / PIRG_W in their PID table (2003-04 Q / L) learn the ECU's own
        # filling line rl = (ps - pirg) x f from its live PS_W / RL_W pairs (least squares). With
        # ve 0.88 the ECU's pressure model ran 1.3-1.37 x the bench's (40LNHJ tip-in 2098 against
        # 1524 hPa) and its boost / manifold ratio check stored ECM-6814 (paths 102 / 105).
        self._lin = None
        if self._fup is None:
            p, r = pid.get('PS_W'), pid.get('RL_W')
            if isinstance(p, int) and isinstance(r, int) and car.e.A.get('MSHFM_W'):
                self._lin = dict(ps=p, rl=r, S=[0.0] * 5, run=0)
        # from the first crank revolution the bench fills on a line close to the ECU's own (until
        # the live FUPSRL / PIRG pair or the learnt line replaces it): with ve 0.88 the ECU's ps
        # model ran 1.08-1.65 x PVDKDS_W in the first seconds (40GPHJ SFPLKVDK, 50QFHJ ECM-6814)
        if self._lin is not None: self.fups = self.LIN0 + (self.KUMS0,)

    KUMS0 = DISP / 2 * 1.293 * 60.0 / 100.0   # kg/h per rpm per %: rl 100 % = DISP/2 of 0 C / 1013 hPa air per rev
    LIN0 = (0.068, 65.0)                       # %/hPa, hPa: the 2005+ ECUs' own live line at idle
    LIN_SETTLE_S = 10.0                  # running time before learning (cranking samples: SFPUFSKA)
    def _lin_step(self, car):
        L = self._lin; e = car.e
        if self.rpm < 500: L['run'] = 0; return
        L['run'] += 1
        x = R(e, L['ps']) / 25.6; y = R(e, L['rl']) * 0.0234375; maf = R(e, e.A['MSHFM_W']) * 0.1
        if L['run'] < self.LIN_SETTLE_S / self.dt or not (y > 5.0 and maf > 3.0 and 50 < x < 3000): return
        k = maf / (self.rpm * y)
        if 3e-4 < k < 2e-3:
            if self._kums is None: self._kums = k
            elif abs(self.mdot - maf) < 0.03 * maf + 0.5: self._kums += 0.002 * (k - self._kums)
        S = L['S']; a = 0.99998
        for i, v in enumerate((1.0, x, y, x * x, x * y)): S[i] = a * S[i] + v
        n = S[0]; mx, my = S[1] / n, S[2] / n; vx = S[3] / n - mx * mx
        if vx < 2500 or self._kums is None: return
        f = (S[4] / n - mx * my) / vx
        if not 0.02 < f < 0.2: return
        pirg = mx - my / f
        if 0 <= pirg < 400: self.fups = (f, pirg, self._kums)

    def fups_step(self, car):
        if self._fup is None:
            if getattr(self, '_lin', None): self._lin_step(car)
            return
        e = car.e; a, b, rla = self._fup
        f = R(e, a) * 0.3 / 65536.0; pirg = R(e, b) / 25.6
        rl = R(e, rla) * 0.0234375; maf = R(e, e.A['MSHFM_W']) * 0.1 if e.A.get('MSHFM_W') else 0.0
        # learn only while rpm and load are steady (within a few % of their ~0.5 s average): in the
        # pull-away after idle _kums fell 0.00091 -> 0.0004 in ~4 s, air and boost dropped under
        # the ECU's ps model (PS_W 1731 vs PVDKDS_W 1258 hPa) and SFPLKVDK 3203 stored
        st = getattr(self, '_fst', None)
        if st is None or self.rpm < 500: st = self._fst = [self.rpm, rl]   # not averaged from key-on
        st[0] += 0.003 * (self.rpm - st[0]); st[1] += 0.003 * (rl - st[1])
        steady = abs(self.rpm - st[0]) < 0.02 * self.rpm + 10 and abs(rl - st[1]) < 0.03 * rl + 0.5
        # 20FWHJ: RL_W at idle comes from the throttle model (target 0x301FAA = msdk path, 26.5 %
        # against the MAF's 36.6 %), not the MAF; the MAF load rl_HFM (A['RL_HFM'], 0x301FAE =
        # (F816 + F87C) x 0x2155 / 0x301FB0 - dyn. term, 0x6AB7E) gives the ECU's own kg/h-to-load ratio
        rk = R(e, e.A['RL_HFM']) * 0.0234375 if e.A.get('RL_HFM') else rl
        # nor while the ECU's ps model runs above its boost pressure (PS_W > PVDKDS_W): its RL_W is
        # then not the MAF's load (50GPHJ, 4th -> 5th at 60 km/h and rl 100 %: maf / (nmot x rl)
        # fell 0.00099 -> 0.00075, _kums followed 0.00097 -> 0.00087 and PS_W / PVDKDS_W ran to
        # 1.38, SFPLKVDK 3203 at 923 s of the cold OBD cycle)
        psv = getattr(self, '_psv', None)
        under = psv is None or R(e, psv[0]) <= R(e, psv[1])
        if self.rpm > 500 and rk > 5.0 and maf > 3.0 and steady and under and abs(self.mdot - maf) < 0.03 * maf + 0.5:
            k = maf / (self.rpm * rk)
            if 3e-4 < k < 2e-3:
                if self._kums is None: self._kums = k
                else: self._kums += 0.002 * (k - self._kums)
        if not (0.02 < f < 0.2) or not (0 <= pirg < 400): return
        self.fups = (f, pirg, self._kums or self.KUMS0)

    def thr_flow(self, pv, ps):          # kg/s
        p0 = pv * 100.0
        return CD * self.area() * p0 / math.sqrt(RGAS * TIN) * psi(ps / pv)

    def solve_ps(self, rpm):
        lo, hi = 50.0, self.pvdk
        if rpm < 50: return self.pvdk
        purge = self.purge_kgh / 3600.0          # canister purge gas enters behind the throttle
        for _ in range(40):
            mid = (lo + hi) / 2
            if self.thr_flow(self.pvdk, mid) + purge > self.cyl_flow(mid, rpm): lo = mid
            else: hi = mid
        return (lo + hi) / 2

    # ---- Fuel path: injectors, canister purge (15 Dec) ----------------------------------------
    # The engine burns what the injectors deliver plus the fuel vapour that comes in with the
    # purge gas (valve model: purge_step). Injected (relative to the ECU's load, %): rl / lamsbg x fr x fra + rkat - rkte,
    # the ECU's own fuel path (RK_W without its wall-film term), times `inj` (injector flow error,
    # 1.0 = exact; >1 rich). Purge gas: the valve's flow x `purge_ok` (0 = valve stuck shut), of which `Canister.conc()` is fuel vapour. The ECU's guess of that vapour is
    # FTEAD_W (x 0.001953 = 14.7 x vapour fraction); the bench truth comes from the canister.
    inj = 1.0
    purge_ok = 1.0
    dt = STEP_S
    FUEL_NAMES = ('FRA_W', 'RKAT_W', 'RKTE_W', 'MSTE_W', 'FTEAD_W', 'TATEOUT')

    def _fuel_addrs(self, car):
        if not hasattr(self, '_fa'):
            import addrs
            sw = car.A.get('_software') or addrs.software_name(car.f)
            pid = addrs._pid(sw) if sw else {}
            fa = {n: pid.get(n) for n in self.FUEL_NAMES}
            self._fa = fa if all(isinstance(v, int) for v in fa.values()) else None
        return self._fa

    # Purge valve (TEV): flow from its own duty TATEOUT and the manifold vacuum, not from the
    # ECU's estimate MSTE_W (the ECU sets that to 0 while it runs its own valve test, B_DTES,
    # ramping the duty to 100 %: a bench that followed MSTE_W saw no flow and the test stored
    # SFPTES 3203). Opens above ~7.5 % duty; TEV_MAX kg/h fully open at idle vacuum, fitted to
    # 40LRHJ's own MSTE_W against TATEOUT (duty 30 -> 0.17, 80 -> 0.84 kg/h); sonic below a
    # pressure ratio of 0.53, none under boost (check valve).
    TEV_MAX, TEV_OPEN = 3.4, 0.075
    def purge_step(self, car):
        """True purge gas flow (kg/h) and the canister it empties."""
        fa = self._fuel_addrs(car)
        if fa is None or self.rpm < 300:
            self.purge_kgh = 0.0; return
        duty = B(car.e, fa['TATEOUT']) * 0.00390625
        pr = self.ps / max(1.0, self.pvdk if self.pvdk < PAMB else PAMB)
        dp = 1.0 if pr <= 0.53 else math.sqrt(max(0.0, 1.0 - ((pr - 0.53) / 0.47) ** 2))
        if self.ps >= PAMB: dp = 0.0
        self.purge_kgh = self.TEV_MAX * max(0.0, duty - self.TEV_OPEN) / (1 - self.TEV_OPEN) * dp * self.purge_ok
        self.can.step(self.dt, self.purge_kgh, self.c.coolant_c)

    def fuel_lambda(self, e):
        """Exhaust lambda from air and fuel, or None when this software's fuel names are not known."""
        fa = getattr(self, '_fa', None)
        if not fa: return None
        S = lambda v: v - 65536 if v >= 32768 else v
        rl = R(e, e.A['RL_W']) * 0.0234375
        if rl < 1.0: return None
        lamsbg = R(e, e.A['LAMSBG_W']) / 4096.0 or 1.0
        fr = R(e, e.A['FR_W']) / 32768.0 or 1.0
        fra = R(e, fa['FRA_W']) / 32768.0 or 1.0
        rkat = S(R(e, fa['RKAT_W'])) * 0.046875
        rkte = S(R(e, fa['RKTE_W'])) * 0.046875
        injected = max(0.0, rl / lamsbg * fr * fra + rkat - rkte) * self.inj / self.fuel_err
        # vapour fuel relative to the stoichiometric fuel of the cylinder air, in load units
        vap = rl * 14.7 * self.can.conc() * self.purge_kgh / max(1.0, self.mdot)
        return rl / max(0.05, injected + vap)
    # --------------------------------------------------------------------------------------------

    # Idle speed from torque (16 Dec). With the pedal released and the engine idling, rpm comes
    # from a torque balance: J dn/dt = indicated torque - losses. Indicated torque is the ECU's
    # own MIIST_W: its load (which follows the model air, purge gas included) times its spark
    # efficiency, so the idle controller (air and spark) really governs the speed, and any extra
    # air (purge, a leak) shows as torque it has to take back (DMLLRI_W). Losses are latched from
    # MIIST_W when the model takes over (the engine is steady then), rise IDLE_SLOPE per rpm, plus `idle_bias` (% torque, e.g. an AC load or a tight engine). 'follow' = the old
    # behaviour (rpm stepped toward NSOL). Off the pedal-released idle, Vehicle or the drive sets rpm.
    idle_model = 'torque'
    idle_bias = 0.0
    IDLE_SLOPE = 0.004    # % torque per rpm: losses rise with speed (~8 % at 700 rpm, ~10 % at 1200)
    IDLE_K = 120.0        # rpm/s per % torque surplus (B5254T: ~1 % = 3.5 Nm on ~0.17 kg m2)
    # ceiling of the idle torque model, kept below its 1700 rpm exit bound: at exactly 1700 (NMOT_W
    # 1700.00 on 50GNHJ / 50WRHJ-H10) the model dropped out and nothing brought rpm down again; the
    # engine sat at 1700 rpm in overrun fuel cut, standing (SFPVFZ 3803, front heater check never ran)
    IDLE_NMAX = 1680.0
    # Builds whose PID table names MDVERL_W (all 2005+): the loss is the ECU's own loss torque
    # MDVERL_W (what its idle pre-control expects the engine to need) + idle_bias, with the hand-
    # over difference fading out (IDLE_TAU). Latched from MIIST at 850 rpm after the final stop
    # (ECU cutting torque hard then: L0 0.07-0.6 %) the loss left the engine 100-270 rpm over
    # NSTAT with the integrator at LIMIN (SFPLLRH 3103 on H9Z / H10, Z8Z path 89). rpm moves at
    # most IDLE_RATE rpm/s (>= 130 rpm/s gave SFPUFRLIP on 50GPHJ).
    IDLE_RATE, IDLE_TAU = 100.0, 4.0
    # MDVERL_W builds, first start: torque drives rpm from the start flare (no settle, offset or rate
    # limit), so the cat-heating flare reaches NSTAT (Z8Z 1790 rpm, 0x21D2A; held at 1680 it stored
    # ECM-951C, path 90). Ceiling 1880 with the exit bound above it (1950), see IDLE_NMAX.
    IDLE_NMAX_T, IDLE_NEXIT_T = 1880.0, 1950.0

    def idle_torque(self, car):
        e = car.e
        a = getattr(self, '_miist', None)
        if not hasattr(self, '_miist'):
            import addrs
            sw = car.A.get('_software') or addrs.software_name(car.f)
            P = addrs._pid(sw) if sw else {}
            v = P.get('MIIST_W'); w = P.get('MDVERL_W')
            self._miist = a = v if isinstance(v, int) else None
            self._mdv = w if isinstance(w, int) else None
            self._it = None; self._started = False
        if a is None: return False
        nexit = self.IDLE_NEXIT_T if self._mdv else 1700
        if getattr(car, 'd', 0.08) > 0.1 or not 450 < self.rpm < nexit or not car.learned or getattr(car, 'speed', 0) > 3:
            if self._it is not None and self._mdv: self._started = True
            self._it = None; self._settle = 0; return False
        mi = R(e, a) * 0.00152587890625
        if self._it is None:
            if self._mdv and not self._started:
                self._it = [self.rpm, 0.0]; self._first = True    # first start: from the flare on
            else:
                # take over once the engine has run ~3 s steady at idle
                self._settle = getattr(self, '_settle', 0) + 1
                if self._settle < 2000: return False
                if self._mdv: self._it = [self.rpm, mi - R(e, self._mdv) * 0.00152587890625]   # n, hand-over offset
                else: self._it = [self.rpm, mi, self.rpm]    # n (float), latched loss, n at latch
                self._first = False
        if self._mdv:
            n = self._it[0]
            self._it[1] *= math.exp(-self.dt / self.IDLE_TAU)
            loss = R(e, self._mdv) * 0.00152587890625 + self.idle_bias + self._it[1]
            dn = (mi - loss) * self.IDLE_K * self.dt
            if not self._first:
                lim = self.IDLE_RATE * self.dt; dn = max(-lim, min(lim, dn))
            n = max(450.0, min(self.IDLE_NMAX_T, n + dn))
        else:
            n, L0, n0 = self._it
            loss = L0 + self.IDLE_SLOPE * (n - n0) + self.idle_bias
            n = max(450.0, min(self.IDLE_NMAX, n + (mi - loss) * self.IDLE_K * self.dt))
        self._it[0] = n
        if abs(n - self.rpm) >= 2:
            e.crank(n, cc=(15,), bits=(15,))
        return True

    map_sensor = None     # (m hPa/V, c hPa): MAP sensor on ch0 instead of the MAF servo (speed density)
    ch0_volts = None      # forced ch0 voltage (sensor fault tests), overrides map_sensor
    follow_idle = True    # pedal released and idling: rpm settles on the ECU's own idle target
    follow_idle_w = False # also on the 2005+ G builds (word target NSOL_W)
    def idle(self, car):
        """The bench sets rpm; it does not come from torque. Held fixed while the ECU asks for
        another idle speed, its idle controller runs out of authority (40LRHJ SFPLLR at 7 s, the
        throttle wide open). So with the pedal released and the engine idling, rpm moves toward
        NSOL (x10 rpm, byte; where the software's PID table names it) in 20 rpm steps."""
        if not hasattr(self, '_nsol'):
            import addrs
            sw = car.A.get('_software') or addrs.software_name(car.f)
            v = addrs._pid(sw).get('NSOL') if sw else None
            self._nsol = v if isinstance(v, int) else None; self._n = 0
            # 2005+ G builds: no NSOL byte; the idle controller's word target (addrs.nsol_w, x0.25)
            self._nsol_w = car.A.get('NSOL_W') if self._nsol is None and self.follow_idle_w else None
        self._n += 1
        if self.idle_model == 'torque' and self.idle_torque(car): return
        if (self._nsol is None and not self._nsol_w) or self._n % 40 or getattr(car, 'd', 0.08) > 0.1: return
        if not 400 < self.rpm < 1700: return
        raw = B(car.e, self._nsol) * 10 if self._nsol is not None else R(car.e, self._nsol_w) * 0.25
        tgt = max(600, min(1500, raw))
        if abs(tgt - self.rpm) > 20:
            car.e.crank(self.rpm + (20 if tgt > self.rpm else -20), cc=(15,), bits=(15,))

    # Knock that follows the spark advance (16 Dec, round 2). A knock limit KL(rl, rpm) in
    # degrees before TDC, fitted to 50GPHJ's own stock ignition (zwout) with a margin: stock at
    # 98 RON stays 2..6 deg below it (WOT 4200-6100 rpm at rl ~150 %: zwout 17..20 deg; rl 100..130
    # at 2000-3200 rpm: 14..23 deg). Each knock window (KnockIC.spark) takes the measured
    # cylinder's angle, zwout + wkrm - |dwkrz_cyl| (zwout already has the current cylinder's
    # retard in it), and above KL knocks with chance 0.25 per degree (max 0.8), size 1 + 0.5 per
    # degree (max 4). The ECU's own retard then pulls the angle back under KL, as on a car.
    # `octane` moves KL by 1.2 deg per RON (95: -3.6, 91: -8.4); knock_model False turns it off.
    # Below rl 70 % (B_KR off at light load anyway) no knock.
    knock_model = True
    octane = 98.0
    KL0, KL_RL, KL_N, KL_RON = 26.5, 0.24, 2.8, 1.2

    def knock_limit(self, rl, rpm):
        return (self.KL0 - self.KL_RL * (rl - 100.0) + self.KL_N * (rpm - 2000.0) / 1000.0
                + self.KL_RON * (self.octane - 98.0))

    def _spark_setup(self, car):
        import addrs
        sw = car.A.get('_software') or addrs.software_name(car.f)
        pid = addrs._pid(sw) if sw else {}
        zw, rl = pid.get('ZWOUT'), pid.get('RL_W')
        self._kn = None
        if not (isinstance(zw, int) and isinstance(rl, int)): return
        kr = {}
        try:
            import drivecycle
            kr = drivecycle.kr_addrs(sw)
        except Exception: pass
        dw = [kr.get('dwkrz_%d' % i) for i in range(5)]
        self._kn = (zw, rl, kr.get('wkrm'), dw if all(dw) else None)
        car.knock.spark = self.spark_knock

    def spark_knock(self, cyl):
        """(prob, size) for a knock window of ECU cylinder index cyl, or None."""
        if not (self.knock_model and self._kn and self.burning): return None
        e = self.c.e
        zw_a, rl_a, wkrm_a, dw = self._kn
        rl = R(e, rl_a) * 0.0234375
        if rl < 70.0 or self.rpm < 1000: return None
        sb = lambda a: ((B(e, a) ^ 0x80) - 0x80) * 0.75
        zw = sb(zw_a)
        if dw and wkrm_a: zw += abs(sb(wkrm_a)) - abs(sb(dw[cyl % 5]))
        x = zw - self.knock_limit(rl, self.rpm)
        if x <= 0: return None
        return min(0.8, 0.25 * x), min(4.0, 1.0 + 0.5 * x)

    def __call__(self, car):
        e = car.e
        self.dt = STEP_S * 40e6 / e.clock_hz()
        if not hasattr(self, '_kn'): self._spark_setup(car)
        if not hasattr(self, '_fup'): self._fups_setup(car)
        self.rpm = R(e, e.A['NMOT_W']) * 0.25
        self.fups_step(car)
        if self.follow_idle: self.idle(car)
        self.purge_step(car)
        if self.misfire is not None: self.misfire_step(car)
        self.ps = self.solve_ps(self.rpm)
        self.mdot = self.cyl_flow(self.ps, self.rpm) * 3600.0         # kg/h, into the cylinders
        # turbo: spool needs rpm and flow; wastegate duty ldtvm (0x301861, x0.390625 %) raises the target
        duty = B(e, e.A['LDTVM']) * 0.390625 / 100.0 if e.A.get('LDTVM') else 0.0
        if self.auto: self.size_turbo(e)
        # (50 + 300 since round 5: with (60, 400) the higher-boost G builds reached only +550 hPa at
        # 2700 rpm / 280 kg/h with the wastegate duty the ECU allows, which stored SFPLDRA)
        spool = max(0.0, min(1.0, (self.mdot - 50.0) / 300.0))
        # the turbo runs out of breath at high rpm: max boost falls by `fade` from 4500 to 6500 rpm
        bmax = self.bmax * (1 - self.fade * max(0.0, min(1.5, (self.rpm - 4500) / 2000.0)))
        target = PAMB + 1000.0 * spool * (0.35 + (bmax - 0.35) * duty)
        self.pvdk += (target - self.pvdk) * min(1.0, self.dt / self.tau)
        if abs(self.pvdk - car.pvdk) > 3:
            car.pvdk = self.pvdk; car.feed()
        # Speed density bench (17 Dec): a manifold pressure sensor on the MAF wire instead of the MAF.
        # map_sensor = (m hPa/V, c hPa): ch0 carries V = (ps - c) / m of the bench manifold pressure,
        # 10-bit over 5 V. ch0_volts (a number) overrides it: 0.0 = unplugged, 5.0 = shorted to 5 V.
        if self.map_sensor is not None or self.ch0_volts is not None:
            if self.ch0_volts is not None: v = self.ch0_volts
            else: m, c = self.map_sensor; v = (self.ps - c) / m
            e.adc(0, int(max(0, min(1023, round(v * 1023 / 5.0)))))
            self.lambda_sensors(e)
            return
        # MAF: servo the ADC until the ECU reads the model flow
        if e.A.get('MSHFM_W'):
            ecu = R(e, e.A['MSHFM_W']) * 0.1
            # the MAF sees only the throttle air; purge gas bypasses it
            self.maf = max(0x30, min(0x3FF, self.maf + 0.01 * (self.mdot - self.purge_kgh - ecu)))
        e.adc(0, int(self.maf))
        self.lambda_sensors(e)

    # Misfire (16 Dec): misfire = (index 1-5, rate 0..1) or None. The crank wheel generator in the
    # C core slows the crank through one firing segment (720/5 deg) at the given rate, by up to
    # MF_AMP x load x (800/rpm)^2 of the tooth period at mid-segment (the torque lost in one stroke
    # over the rotating inertia: the dip grows with load and falls with rpm squared).
    # `index` is the ECU's own: a misfire made this way moves LUTS<index> and FZABG_W_<index>.
    # Probe (50GPHJ, segment 0 = the first 24 tooth slots after the 60-2 gap): segment k ->
    # index (k + 2) mod 5 + 1, so MF_SEG maps index -> segment. Which physical cylinder an index
    # is (cylinder number or firing order 1-2-4-5-3) is not settled by this; see VIRTUAL_CAR_50GPHJ.md.
    misfire = None
    MF_AMP, MF_OFFSET = 0.4, 0
    MF_SEG = {1: 3, 2: 4, 3: 0, 4: 1, 5: 2}
    def misfire_step(self, car):
        self._mfn = getattr(self, '_mfn', 0) + 1
        if self._mfn % 100 != 1: return
        cyl, rate = self.misfire
        rl = R(car.e, car.e.A['RL_W']) * 0.0234375
        amp = self.MF_AMP * max(0.3, rl / 20.0) * (800.0 / max(500.0, self.rpm)) ** 2
        prob = [0.0] * 5; prob[self.MF_SEG[cyl]] = rate
        car.e.misfire(prob, min(0.6, amp), self.MF_OFFSET)

    def size_turbo(self, e):
        self._size_turbo(e)
        # Overshoot cap (round 6): the 2003-04 40L ECUs expect much less boost per % duty than
        # this turbo gives; at full flow the bench made 1950-2020 hPa against a 1660-1760 request
        # (SFPLDO 6805, SFPMDB 980A). Boost more than 150 hPa over the request for 0.3 s at full
        # flow lowers a cap on bmax at 0.2 bar/s; the ratchet never lifts bmax over it.
        cap = getattr(self, '_bcap', self.BMAX)
        a = e.A.get('PLSOL_W')
        if a and self.rpm > 1500:
            raw = R(e, a); pl = raw * 0.0390625
            duty = B(e, e.A['LDTVM']) * 0.390625 / 100.0 if e.A.get('LDTVM') else 0.0
            if raw < 0xF000 and pl > PAMB + 300 and duty > 0.2 and self.mdot > 320 and self.pvdk - pl > 150:
                self._ovt = getattr(self, '_ovt', 0.0) + self.dt
                if self._ovt > 0.3: cap = max(0.6, min(cap, self.bmax) - 0.2 * self.dt)
            else:
                self._ovt = 0.0
        self._bcap = cap
        self.bmax = min(self.bmax, cap)

    def _size_turbo(self, e):
        """Max boost (bar at 100 % duty) = highest boost request seen (gauge) / 0.65, at most
        BMAX: the ECU's request then sits at ~65 % of what the turbo can make, as on a stock car.
        50GPHJ (request ~0.92 bar) keeps 1.4; 40LRHJ (~0.72 bar) gets ~1.1."""
        a = e.A.get('PLSOL_W')
        if not a or self.rpm < 1500 or getattr(self.c, 'd', 0.08) < 0.3: return
        raw = R(e, a)
        if raw >= 0xF000: return                # 0xFFFF right after start on 40LRHJ
        pl = raw * 0.0390625 - PAMB
        # filtered (~0.5 s): the request spikes for a moment at tip-in (40LRHJ ~1.25 bar for a few
        # ms against ~0.72 sustained)
        self.pl_f = getattr(self, 'pl_f', 0.0) + (pl - getattr(self, 'pl_f', 0.0)) * 0.003
        self.pl_n = getattr(self, 'pl_n', 0) + 1
        if self.pl_n < 700: return               # ~1 s of pedal before the filter is trusted
        if 0 < self.pl_f < 2500 and self.pl_f > self.pl_max:
            self.pl_max = self.pl_f
            self.bmax = min(self.BMAX, max(0.6, self.pl_f / 1000.0 / 0.65))

    # CJ125 UA = 1.5 V (raw 307) at zero pump current (lambda 1) and in calibration mode (INIT1 bit 2,
    # set by the ECU while the sensor warms up: KUSVKFT_W 0x3035D2 integrates 3072 - 10 x raw then,
    # past +-205 -> SFPICLSU 3103). Away from lambda 1 the raw is servoed (trim) until LAMSONI_W
    # reads the model lambda; the table below only seeds the trim (shape, not absolute).
    LSU_REF = 307.0
    LSU_TABLE = ((250, 0.70), (300, 0.901), (350, 1.060), (380, 1.248), (400, 1.416), (420, 1.622),
                 (450, 2.090), (500, 3.474), (560, 6.0))
    def lsu_raw(self, lam):
        t = self.LSU_TABLE
        if lam <= t[0][1]: return t[0][0]
        for (r0, l0), (r1, l1) in zip(t, t[1:]):
            if lam <= l1: return r0 + (r1 - r0) * (lam - l0) / (l1 - l0)
        return t[-1][0]
    LSU_AIR = 700        # CJ125 UA raw with the sensor in air (ECU shows 15.9; no combustion)
    # Exhaust lambda is never steady at a sensor: cylinder-to-cylinder spread and cycle-to-cycle
    # variation move it ~+-1-2 % at idle. A perfectly steady lambda 1 kept the -2004 builds out
    # of closed loop on a warm start: they call the sensor active only after |LAMSONI_W - 1|
    # passes 0.5 % (40LRHJ 0x6535C, [578E] = 20 / 4096) for 20 calls. A zero-mean ripple, +-1.5 %
    # at ~1.4 Hz (deterministic: the random streams stay as they were).
    RIPPLE, RIPPLE_HZ = 0.015, 1.4
    def ripple(self, e, phase=0.0):
        t = e.states / e.clock_hz()
        return 1.0 + self.RIPPLE * math.sin(2 * math.pi * (self.RIPPLE_HZ * t + phase))

    def lambda_sensors(self, e):
        """Exhaust lambda = the ECU's final target lamsbg (0x30294A) / closed-loop factor fr
        (0x30281A) x fuel_err (>1 = the engine runs leaner than the ECU thinks), with a short
        gas-transport lag. The bench engine has perfect injectors and no purge vapour, so the
        ECU's own fuel request is exactly met; fuel_err is the knob for a real-car fuelling error.
        (rl_w / rk_w is not usable: rk_w carries the ECU's adaptation / purge terms and moves 8 %
        with load at lamsbg 1.) The wideband (CJ125 UA, ch6) is servoed until LAMSONI_W
        (0x302736) reads it; the post-cat narrowband (ch7 -> USHK, ~0.94 x raw + 38) switches
        around lambda 1."""
        A = e.A
        if not (A.get('LAMSBG_W') and A.get('FR_W') and A.get('LAMSONI_W')):
            # this software's lambda variables are not known yet: a sensor at lambda 1 once running
            self.lam = 1.0 if self.rpm > 300 else 4.0
            e.adc(6, int(self.LSU_REF if self.rpm > 300 else self.LSU_AIR))
            e.adc(7, int((126 - 38) / 0.94)); return
        burning = self.rpm > 300 and (R(e, A['TE_W']) > 0 if A.get('TE_W') else True)
        # B_SA (overrun fuel cut): the ECU can hold a non-zero TE_W while it cuts the cylinders on a
        # lift-off; the gas is then air. 50GPHJ checks exactly that (0x6D21A: after 30 calls of B_SA
        # the wideband UA must read lean, else SFPLSUIP 3803 'IP line').
        if burning:
            if not hasattr(self, '_b_sa'):
                import addrs
                sw = self.c.A.get('_software') or addrs.software_name(self.c.f)
                v = addrs._pid(sw).get('B_SA') if sw else None
                self._b_sa = v if isinstance(v, tuple) else None
            if self._b_sa is not None and (R(e, self._b_sa[0]) >> self._b_sa[1]) & 1:
                burning = False
        if burning and not self.burning:          # first combustion: no lag from the in-air reading
            self.lam = min(4.0, max(0.6, R(e, e.A['LAMSBG_W']) / 4096.0 * self.fuel_err))
            self.trim = self.lsu_raw(self.lam) - self.lsu_raw(1.0)
        self.burning = burning
        if burning:
            fl = self.fuel_lambda(e)
            if fl is None:
                fr = R(e, e.A['FR_W']) / 32768.0 or 1.0
                fl = R(e, e.A['LAMSBG_W']) / 4096.0 / fr * self.fuel_err
            lam = min(4.0, max(0.6, fl * self.ripple(e)))
            self.lam += (lam - self.lam) * min(1.0, self.dt / 0.08)
            meas = R(e, e.A['LAMSONI_W']) / 4096.0
            if self.c.cj.init1 & 0x04:                    # CJ125 INIT1.LA: calibration, UA = Uref
                self.lsu = self.LSU_REF
            else:
                if 0.3 < meas < 15.0:
                    self.trim += max(-4.0, min(4.0, 25.0 * math.log(self.lam / meas)))
                self.trim = max(-250.0, min(390.0, self.trim))
                self.lsu = max(50.0, min(700.0, self.LSU_REF + self.trim))
        else:
            self.lam = 4.0; self.lsu = self.LSU_AIR
        e.adc(6, int(round(self.lsu)))
        if A.get('LSU2') and getattr(self.c, 'lsu2', None) is not None: self.lambda_bank2(e, A['LSU2'], burning)
        # behind the catalyst: its oxygen storage damps the front lambda (Catalyst)
        lam_post = self.cat.step(self.dt, self.lam if burning else 4.0, self.mdot) if self.cat else self.lam
        ushk = 126 + 80 * math.tanh((1.0 - lam_post) / 0.012)      # rich ~205, lean ~46
        # a cold narrowband sensor gives no Nernst voltage: the ECU's bias (~0.45 V, USHK ~94)
        # until its ceramic is hot (Car.post: heated by the ECU's post-cat heater output)
        act = self.c.post.active() if getattr(self.c, 'post', None) is not None else 1.0
        ushk = 94 + (ushk - 94) * act
        raw = (ushk - 38) / 0.94
        raw = self.post_loaded(e, raw)
        e.adc(7, int(max(0, min(1023, raw))))

    # Rear sensor internal resistance (16 Dec, round 3). For its Ri measurement (calc_USHK,
    # 50GPHJ 0x6F51A; RINH_W 0x3027CE, used by the rear heater check SFPHSH) the ECU switches a
    # load onto the sensor (FD32.9 -> FD32.2 -> output image FD86 bit 6, sent to the power stage
    # over SSC, 0x7584E) and reads ch7 before and at the end. It computes Ri from the change with a
    # 4225 ohm load (0x211C4) and a 23500 ohm input (0x211C8). The bench: Ri = POST_RI0 at 600 C,
    # Arrhenius with POST_RI_K (150 ohm hot, ~2.4 k at 350 C, ~15 k at 250 C); the reading is
    # always the input-loaded voltage, and with the load on the divider drops it further. The load
    # output is found by code shape (BMOV FDxx.2, FDxx.9 then JNB FDxx.2 / OR image, mask);
    # without it (and before this) the ECU saw no drop: Ri ~0 and no SFPHSH result.
    POST_RI0, POST_RI_K, POST_RL, POST_RIN = 150.0, 6000.0, 4225.0, 23500.0

    # 17 Dec (round 4): the load is a PULL-UP to the 5 V reference, not to ground. The ECU's
    # formula (0x6F910..0x6FA28) is Ri' = 4225 x (U_on - U_off) / (U_ref - U_on), U_ref = raw 1024
    # (0x4CD - 0xCD), then removes the 23500 ohm input in parallel; a result with U_on <= U_off
    # is thrown away (0x6F936). With the pull-down the bench gave, every result was negative, so
    # RINH_W stayed 0, 3014B9.1 never set and SFPHSH was never tested.
    POST_UREF = 1024.0
    def post_loaded(self, e, raw):
        """ch7 raw with the Ri load as the ECU switches it: `raw` is the reading without it (the
        sensor through its Ri into the ECU's input resistance)."""
        if not hasattr(self, '_pl'):
            self._pl = find_post_load(getattr(self.c, 'f', None))
        post = getattr(self.c, 'post', None)
        if not self._pl or post is None: return raw
        a, m = self._pl
        if not R(e, a) & m: return raw
        ri = self.POST_RI0 * math.exp(self.POST_RI_K * (1.0 / (max(post.t, 20.0) + 273.0) - 1.0 / 873.0))
        vs = raw * (self.POST_RIN + ri) / self.POST_RIN
        return (vs / ri + self.POST_UREF / self.POST_RL) / (1.0 / ri + 1.0 / self.POST_RIN + 1.0 / self.POST_RL)

    def lambda_bank2(self, e, L, burning):
        """Second wideband (60GPHJ / 60GSHJ, addrs.lsu2_inputs): same exhaust lambda through its own
        controller factor FR2_W, its CJ125 (Car.cj2) and UA channel (ch4), servoed until
        LAMSONI2_W reads it, as bank 1."""
        if not hasattr(self, 'lsu_b2'): self.lsu_b2 = self.LSU_AIR; self.trim2 = 0.0; self.lam2 = 4.0
        if burning:
            fr = R(e, L['FR_W']) / 32768.0 or 1.0
            lam = min(4.0, max(0.6, R(e, e.A['LAMSBG_W']) / 4096.0 / fr * self.fuel_err * self.ripple(e, 0.31)))
            if self.lam2 >= 4.0: self.lam2 = lam; self.trim2 = self.lsu_raw(lam) - self.lsu_raw(1.0)
            self.lam2 += (lam - self.lam2) * min(1.0, self.dt / 0.08)
            meas = R(e, L['LAMSONI_W']) / 4096.0
            if self.c.cj2.init1 & 0x04:
                self.lsu_b2 = self.LSU_REF
            else:
                if 0.3 < meas < 15.0:
                    self.trim2 += max(-4.0, min(4.0, 25.0 * math.log(self.lam2 / meas)))
                self.trim2 = max(-250.0, min(390.0, self.trim2))
                self.lsu_b2 = max(50.0, min(700.0, self.LSU_REF + self.trim2))
        else:
            self.lam2 = 4.0; self.lsu_b2 = self.LSU_AIR
        e.adc(L['ch'], int(round(self.lsu_b2)))


class Vehicle:
    """Car in gear on a flat road. Engine torque ~ 2.3 Nm per % load (B5254T4, ~300 Nm at
    130 %), less pumping/friction. rpm follows the wheels; vehicle speed goes to the ECU
    through Car.speed (ABS speed frame on CAN)."""
    # the car's plant models (coolant warm-up, oil, exhaust gas) read the air flow from the hook;
    # without this they saw 0 kg/h in every drive / coast phase (coolant cooled while driving,
    # the ECU's warm-up model TMRW overtook it: SFPTM on a cold start, then no catalyst monitor)
    mdot = property(lambda self: getattr(self.eng, 'mdot', 0.0))

    grade = 0.0          # road grade (rise / run): a drive phase may set it ({'grade': 0.02})
    def __init__(self, car, engine, rpm_per_kmh=39.0, mass=1750.0, r_wheel=0.33, cda=0.75, crr=0.012):
        self.c, self.eng = car, engine
        self.k = rpm_per_kmh; self.m = mass; self.rw = r_wheel; self.cda = cda; self.crr = crr
        self.v = 0.0; self.n = 0
    def start(self, rpm):
        self.v = rpm / self.k; self.c.speed = self.v; self.c.feed()
        self.c.e.crank(rpm, cc=(15,), bits=(15,))
    def __call__(self, car):
        self.eng(car)
        e = car.e
        rl = R(e, e.A['RL_W']) * 0.0234375
        rpm = self.v * self.k
        torque = 2.3 * rl - (15.0 + 0.004 * rpm)                     # Nm at the crank
        ratio = (rpm * 2 * math.pi / 60) / max(0.1, self.v / 3.6 / self.rw)   # engine rad/s per wheel rad/s
        f = torque * ratio / self.rw - 0.5 * 1.2 * self.cda * (self.v / 3.6) ** 2 - (self.crr + self.grade) * self.m * 9.81
        self.v += f / self.m * self.eng.dt * 3.6
        self.n += 1
        if True:   # update every step: rpm steps look like misfires (SFPMDxx) to the ECU
            car.e.crank(max(600, self.v * self.k), cc=(15,), bits=(15,))
            # Wheel speed to the ABS frame (0.01 km/h) every step, with the small ripple a real
            # wheel-speed signal has: held to whole km/h, a steady cruise sent the same value for
            # minutes and the ECU's stuck-signal check (VROH_W unchanged at speed, 50GPHJ 0x939CA)
            # stored SFPVFZ 3203.
            t = car.e.states / car.e.clock_hz()
            fed = abs(car.speed - self.v) > 1
            car.speed = max(0.0, self.v + 0.05 * math.sin(2 * math.pi * 1.7 * t)) if self.v > 1 else self.v
            if fed: car.feed()
