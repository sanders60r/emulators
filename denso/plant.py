"""Mean-value air path for the Denso (Volvo P3, SH7058) bench.

Ported from me7/car/engine.py and the VAG port (vag/car/plant.py), but in the
SPEED-DENSITY form, because the Denso ECU has no hot-film MAF: it computes load
from a manifold absolute-pressure sensor (MAP). So instead of servoing an air
mass we feed the MAP sensor directly (this is me7's `map_sensor` mode): for the
throttle angle the ECU reads (ThrottleRel, AN8) and the current rpm we solve the
manifold pressure where throttle flow balances cylinder flow, then drive the MAP
sensor (AN2) to that pressure. The ECU's own load (AirCharge / CalcLoad) then
follows the throttle through a physical model instead of sitting at the fixed
analog default. Verified on the 1E10: load tracks MAP directly with no limp
substitution, so no servo loop is needed.

Air path only. Nothing here reads or writes the immobiliser / fuel-cut-enable
path; Denso stays capped at the immo line by design. Warm closed-loop lambda,
cam adaptation and byte-matched calibration remain in the data-gated tier.

    from plant import DensoPlant
    p = DensoPlant(car)          # car = dcar.DensoCar already built
    p.start(idle_rpm=700)        # key-on + spin the engine
    p.set_throttle(0.0); p.drive(2.0)
    p.set_rpm(2500); p.set_throttle(0.6); p.drive(1.5)
    print(p.sample())
"""
import math
import os
import struct
import sys
import warnings

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, 'names')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as _engine

PAMB = 101.3           # kPa ambient
TIN = 303.0            # K charge temperature
RGAS = 287.0           # J/kg/K
CD = 0.75              # throttle discharge coefficient


def psi(pr):
    """Compressible-flow function for air (k=1.4); pr = downstream/upstream."""
    k = 1.4
    prc = (2 / (k + 1)) ** (k / (k - 1))
    pr = min(1.0, max(pr, prc))
    return math.sqrt(2 * k / (k - 1) * (pr ** (2 / k) - pr ** ((k + 1) / k)))


def _spec_table(variant):
    """name -> (addr, bits, type, factor, offset) from denso/names/spec.py."""
    import spec
    rows = getattr(spec, variant)
    return {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in rows}


class DensoPlant:
    # B6304T 3.0 L inline-6 turbo (the 1E10/SI6 target). Provisional for others.
    DISP = 2.953e-3           # m^3
    AMAX = math.pi * 0.032 ** 2   # ~64 mm throttle bore
    VE = 0.90                 # volumetric efficiency
    LEAK = 0.016              # idle/leak throttle area as a fraction of AMAX
    WOT_THR = 100.0           # ThrottleRel (%) at wide-open throttle
    # SI6 / 1E10 analog transfers, characterised in the emulator (count -> physical):
    MAP_A, MAP_B = 0.31013, -33.22    # MAP_kPa  = MAP_A*count + MAP_B   (AN2)
    THR_A, THR_B = 0.14532, -17.85    # ThrRel%  = THR_A*count + THR_B   (AN8)
    AN_MAP, AN_THR, AN_BOOST = 2, 8, 14
    BMAX = 2.3                # bar absolute the turbo can reach
    TAU = 0.35                # turbo lag, s
    FADE = 0.12               # top-end boost fade
    IDLE_RPM = 700
    CAMS = [('TI9C TI0B', [0, 30, 180, 210, 360, 390, 540, 570]),
            ('TI9D TI0C', [90, 120, 270, 300, 450, 480, 630, 660])]

    def __init__(self, car, variant='SI6', **kw):
        self.car = car
        self.variant = variant
        self.hz = getattr(car, 'CPU_HZ', None) or __import__('dcar').CPU_HZ
        self.chan = _spec_table(variant)
        # The engine/throttle/MAP constants below are tuned to the SI6 B6304T 3.0 T.
        # Other variants resolve the right RAM addresses (from spec) but still use
        # these constants, so their airflow magnitude is uncalibrated -- warn, do
        # not block (experimentation stays open).
        if variant != 'SI6':
            warnings.warn('DensoPlant constants are SI6 (B6304T)-tuned; recalibrate '
                          'DISP/AMAX/VE and the AN transfers for %r' % variant, stacklevel=2)
        for k, v in kw.items():
            setattr(self, k.upper(), v)
        self.pvdk = PAMB       # pre-throttle (boost) pressure, kPa
        self.ps = 35.0         # manifold pressure, kPa
        self.mdot = 0.0        # modelled air mass, g/s
        self.eng = None
        self.turbo = 'Swg_DutyOut' in self.chan or 'Scm_BoostPres_Raw' in self.chan

    # ---- channel I/O -------------------------------------------------------
    @property
    def _board(self):
        return self.car.busm.board

    def read(self, name):
        a, bits, typ, fac, off = self.chan[name]
        raw = self.car.ram(a, bits // 8)
        if typ == 'float':
            v = struct.unpack('>f', raw)[0]
        else:
            v = int.from_bytes(raw, 'big', signed=(typ == 'sig'))
        return v * fac + off

    def _set_an(self, ch, count):
        self._board.analog[ch] = int(max(0, min(1023, round(count))))

    # ---- throttle ----------------------------------------------------------
    def set_throttle(self, frac):
        """Command the throttle plate 0 (closed) .. 1 (WOT) via the AN8 ADC."""
        frac = max(0.0, min(1.0, frac))
        thr_pct = frac * self.WOT_THR
        self._set_an(self.AN_THR, (thr_pct - self.THR_B) / self.THR_A)

    def _area(self):
        thr = self.read('ThrottleRel') if 'ThrottleRel' in self.chan else 0.0
        frac = max(0.0, min(1.0, thr / self.WOT_THR))
        phi = frac * math.radians(82)
        return self.AMAX * (1 - math.cos(phi)) + self.AMAX * self.LEAK

    # ---- flows (kPa) -------------------------------------------------------
    def _cyl_flow(self, ps, rpm):          # kg/s into the cylinders
        return self.VE * self.DISP * rpm / 120.0 * (ps * 1000.0) / (RGAS * TIN)

    def _thr_flow(self, pv, ps):           # kg/s past the throttle
        return CD * self._area() * (pv * 1000.0) / math.sqrt(RGAS * TIN) * psi(ps / pv)

    def _solve_ps(self, rpm):
        if rpm < 50:
            return self.pvdk
        lo, hi = 2.0, self.pvdk
        for _ in range(40):
            mid = (lo + hi) / 2
            if self._thr_flow(self.pvdk, mid) > self._cyl_flow(mid, rpm):
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    # ---- engine spin -------------------------------------------------------
    def _run(self, seconds):
        n = int(seconds * self.hz)
        step = self.hz // 1000
        done = 0
        while done < n:
            self.car.run(step)
            done += step

    def start(self, idle_rpm=None):
        """Key-on, then spin the 60-2 crank + cams and idle the engine."""
        self._run(3.0)
        self.eng = _engine.Engine(self.car)
        self.eng.wheel(60, 2)
        self.eng.route('TI10 TI0A', self.CAMS)
        self.eng.rpm(idle_rpm or self.IDLE_RPM)
        self.set_throttle(0.0)
        self._run(2.0)

    def set_rpm(self, rpm):
        if self.eng is not None:
            self.eng.rpm(rpm)

    # ---- one update --------------------------------------------------------
    def step(self, dt):
        rpm = self.read('Scm_Ne') if 'Scm_Ne' in self.chan else 0.0
        self.ps = self._solve_ps(rpm)
        self.mdot = self._cyl_flow(self.ps, rpm) * 1000.0      # g/s
        if self.turbo:
            spool = max(0.0, min(1.0, (self.mdot - 8.0) / 90.0))
            bmax = self.BMAX * (1 - self.FADE * max(0.0, min(1.5, (rpm - 4500) / 2000.0)))
            target = PAMB + (bmax * 100.0 - PAMB) * spool    # bar*100 = kPa
            self.pvdk += (target - self.pvdk) * min(1.0, dt / self.TAU)
        else:
            self.pvdk = PAMB
        # feed the manifold-pressure sensor (AN2) -> the ECU's load follows it.
        # pvdk is modelled only as the solve_ps ceiling (so MAP can exceed ambient
        # under boost); the pre-throttle boost sensor (AN14) has its own transfer and
        # drives boost control, not load, so it is left at the board default here.
        self._set_an(self.AN_MAP, (self.ps - self.MAP_B) / self.MAP_A)

    def drive(self, seconds, dt=0.02):
        done = 0.0
        while done < seconds - 1e-9:
            self._run(dt)
            self.step(dt)
            done += dt

    def sample(self):
        out = dict(ps=round(self.ps, 1), pvdk=round(self.pvdk, 1), model_gs=round(self.mdot, 2))
        for c in ('Scm_Ne', 'ThrottleRel', 'Scm_InManiPres_Raw', 'AirCharge', 'CalcLoad',
                  'Scm_BoostPres_Raw'):
            if c in self.chan:
                out[c] = round(self.read(c), 2)
        return out


def _demo(variant='si6', rpm=3000):
    import dcar
    import trace_export as T
    path, argv = T.IMAGES[variant]
    car = dcar.DensoCar(path, argv, log=lambda *a: None)
    p = DensoPlant(car, variant=variant.upper())
    p.start()
    p.set_throttle(0.0)
    p.drive(2.0)
    s = p.sample()
    print('idle: %d rpm  MAP %.0f kPa  load %.1f%%  air %.2f g/rev' % (
        s['Scm_Ne'], s['Scm_InManiPres_Raw'], s['CalcLoad'], s['AirCharge']))
    print('\npull @%d rpm' % rpm)
    print('throttle%  thrrel%  MAP kPa  load%  aircharge g/rev  boost kPa')
    p.set_rpm(rpm)
    p.drive(0.6)
    for frac in (0.0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0):
        p.set_throttle(frac)
        p.drive(1.6)
        s = p.sample()
        print('%7.0f   %6.1f  %7.0f  %5.1f  %10.2f      %6.0f' % (
            frac * 100, s.get('ThrottleRel', -1), s['Scm_InManiPres_Raw'],
            s['CalcLoad'], s['AirCharge'], s.get('Scm_BoostPres_Raw', -1)))


if __name__ == '__main__':
    _demo(sys.argv[1] if len(sys.argv) > 1 else 'si6')
