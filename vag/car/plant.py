"""Mean-value air path for the VAG ME7.5 bench (ported from me7/car/engine.py).

Why this exists: the ME7.5 ECU cross-checks the measured air mass (HFM/MAF, ch0)
against its own throttle model and substitutes a limp load when the two disagree,
so simply forcing the MAF raw does not give a believable load -- rl pegs at the
throttle-model value. To get a real pedal -> load response the bench has to feed a
*consistent* throttle + air-mass + rpm triple. This plant does that: for the
throttle angle the ECU actually sees (wdkba) and the current rpm it solves the
manifold pressure where throttle flow == cylinder flow, and then servos the MAF
ADC until the ECU's own air mass (mshfm_w) equals that modelled flow. The ECU then
computes load from a MAF that agrees with the throttle, and rl tracks smoothly.

This is the airflow/load structure only. Warm closed-loop lambda, cam adaptation
and byte-matched calibration stay in the data-gated tier held for every platform;
no immobiliser or emissions behaviour is touched.
"""
import math

PAMB = 1013.0          # mbar ambient
TIN = 303.0            # K charge temperature
RGAS = 287.0           # J/kg/K
CD = 0.75              # throttle discharge coefficient


def psi(pr):
    """Compressible-flow function for air (k=1.4); pr = downstream/upstream."""
    k = 1.4
    prc = (2 / (k + 1)) ** (k / (k - 1))
    pr = min(1.0, max(pr, prc))
    return math.sqrt(2 * k / (k - 1) * (pr ** (2 / k) - pr ** ((k + 1) / k)))


class VagPlant:
    """Air path around a running VagCar. Attach after start(), then drive()."""

    # 1.8T 20V defaults; override per engine family as they are characterised.
    DISP = 1.781e-3            # m^3 (1.8 L)
    # Displacement by family. R4_1.8T is calibrated against a real idle; the V6/V8
    # figures are the engines' nominal swept volume and are NOT yet bench-validated
    # (no running bin for those parts), so their airflow magnitude is provisional.
    DISP_BY_FAMILY = {'R4_1.8T': 1.781e-3, 'V6_2.7T': 2.671e-3, 'V8_4.2': 4.163e-3}
    AMAX = math.pi * 0.029 ** 2   # ~58 mm throttle bore
    VE = 0.92                 # volumetric efficiency through the speed-density term
    LEAK = 0.006              # idle/leak area as a fraction of AMAX (sets the closed-throttle flow)
    WOT_WDKBA = 100.0         # wdkba (%) at wide-open throttle
    CH1_CLOSED, CH1_WOT = 150, 1000   # ch1 raw that reads as closed / WOT (measured on 360101)
    BMAX = 1.8                # bar absolute the turbo can reach at full spool + duty
    TAU = 0.35                # turbo lag, s
    FADE = 0.12               # top-end boost fade

    def __init__(self, car, **kw):
        self.car = car
        fam = getattr(car, 'ecu_cfg', {}).get('family')
        if fam in self.DISP_BY_FAMILY:
            self.DISP = self.DISP_BY_FAMILY[fam]
        for k, v in kw.items():        # kwargs (e.g. DISP=, VE=, LEAK=) override
            setattr(self, k.upper(), v)
        self.pvdk = PAMB       # pre-throttle (boost) pressure, mbar
        self.ps = 300.0        # manifold pressure, mbar
        self.mdot = 0.0        # modelled air mass, g/s
        self.maf_raw = 270     # ch0 raw (idle start point)
        # Turbo only if the ECU has a boost-control path (wastegate duty / boost
        # setpoint). A naturally-aspirated engine (e.g. the 4.2 V8) has none, so its
        # manifold is never driven above ambient.
        self.turbo = car.has('ldtvm') or car.has('plsol') or car.has('pvdkds')

    # ---- throttle ----------------------------------------------------------
    def set_throttle(self, frac):
        """Command the throttle plate, 0 (closed) .. 1 (WOT), via the ch1 ADC."""
        frac = max(0.0, min(1.0, frac))
        raw = int(round(self.CH1_CLOSED + frac * (self.CH1_WOT - self.CH1_CLOSED)))
        self.car.set_adc(thr=raw)

    def _area(self):
        """Effective throttle area (m^2) from the angle the ECU reads (wdkba)."""
        wd = self.car.read('wdkba') if self.car.has('wdkba') else 0.0
        frac = max(0.0, min(1.0, wd / self.WOT_WDKBA))
        phi = frac * math.radians(82)
        return self.AMAX * (1 - math.cos(phi)) + self.AMAX * self.LEAK

    # ---- flows -------------------------------------------------------------
    def _cyl_flow(self, ps, rpm):          # kg/s drawn into the cylinders
        return self.VE * self.DISP * rpm / 120.0 * (ps * 100.0) / (RGAS * TIN)

    def _thr_flow(self, pv, ps):           # kg/s past the throttle
        return CD * self._area() * (pv * 100.0) / math.sqrt(RGAS * TIN) * psi(ps / pv)

    def _solve_ps(self, rpm):
        if rpm < 50:
            return self.pvdk
        lo, hi = 20.0, self.pvdk
        for _ in range(40):
            mid = (lo + hi) / 2
            if self._thr_flow(self.pvdk, mid) > self._cyl_flow(mid, rpm):
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    # ---- one update --------------------------------------------------------
    def step(self, dt):
        car = self.car
        rpm = car.read('nmot_w')
        self.ps = self._solve_ps(rpm)
        self.mdot = self._cyl_flow(self.ps, rpm) * 1000.0      # g/s
        if self.turbo:
            # spool with airflow; wastegate duty (ldtvm, %) raises the ceiling
            duty = (car.read('ldtvm') / 100.0) if car.has('ldtvm') else 0.0
            spool = max(0.0, min(1.0, (self.mdot - 5.0) / 60.0))
            bmax = self.BMAX * (1 - self.FADE * max(0.0, min(1.5, (rpm - 4500) / 2000.0)))
            target = PAMB + (bmax * 1000.0 - PAMB) * spool * (0.35 + 0.65 * duty)
            self.pvdk += (target - self.pvdk) * min(1.0, dt / self.TAU)
        else:
            self.pvdk = PAMB       # naturally aspirated: manifold stays at/below ambient
        # servo the MAF ADC until the ECU's own air mass matches the model
        s = car.fam['sensors']
        if car.has('mshfm_w') and 'maf' in s:
            ecu = car.read('mshfm_w')
            self.maf_raw = max(0x30, min(0x3FF, self.maf_raw + 0.30 * (self.mdot - ecu)))
            car.e.adc(s['maf'], int(self.maf_raw))

    def drive(self, seconds, dt=0.02):
        """Advance the ECU for `seconds`, servoing the air path every `dt`."""
        t0 = self.car.now()
        while self.car.now() < t0 + seconds - 1e-9:
            self.car.ecu.run_until(min(t0 + seconds, self.car.now() + dt))
            self.step(dt)

    def sample(self):
        r = self.car.read
        out = dict(nmot=r('nmot_w'), ps=round(self.ps, 1), pvdk=round(self.pvdk, 1),
                   model_gs=round(self.mdot, 2))
        for c in ('mshfm_w', 'rl', 'ti_b1', 'wdkba', 'plsol', 'ldtvm'):
            if self.car.has(c):
                out[c] = round(r(c), 2)
        return out


def _demo(sw='1037360101', rpm=4000):
    """Boot an ECU, idle it, then ramp the throttle at `rpm` and print the pull."""
    import sys as _sys
    from vagcar import VagCar
    c = VagCar(sw)
    c.start(idle_rpm=900)
    c.run(1.2)
    p = VagPlant(c)
    p.set_throttle(0.0)
    p.drive(2.2)
    s = p.sample()
    print('ECU %s  idle: %.2f g/s  rl %.1f%%  ps %.0f mbar' % (
        sw, s['model_gs'], s.get('rl', -1), s['ps']))
    print('\npull @%d rpm' % rpm)
    print('throttle%  wdkba%  air g/s  rl%   boost mbar')
    c.crank(rpm)
    p.drive(0.6)
    for frac in (0.0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0):
        p.set_throttle(frac)
        p.drive(1.6)
        s = p.sample()
        print('%7.0f   %6.1f  %7.2f  %5.1f  %+6.0f' % (
            frac * 100, s.get('wdkba', -1), s.get('mshfm_w', -1),
            s.get('rl', -1), s['pvdk'] - PAMB))


if __name__ == '__main__':
    import sys
    _demo(sys.argv[1] if len(sys.argv) > 1 else '1037360101')
