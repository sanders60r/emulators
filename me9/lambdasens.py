"""Lambda sensors for the ME9 bench (opt-in: enginerun.py --lambda, or run(..., lambda_=True)).

Front: Bosch LSU wideband behind a CJ125-type interface (me9hw.Cj125 answers the SPI). The
program reads three analog lines through its logical ADC channels (engine.Qadc):
  0x1C  UA, pump-current output. The program's zero is 1.5 V: during the CJ125 calibration
        phases (INIT_REG1 bit 2 set: 0xDC, 0x9C, 0x9D) it averages 10 samples of UA and learns
        the offset against 1.5 V (r13-0x2DE2/-0x2DE0 on P010E500); an offset beyond the
        calibration limit sets "offset error" bits (r13+0x38B2 bits 0/1), which force the Ri to
        its default and lead to E_ICLSU. So UA reads 1.5 V while the CJ125 is calibrating.
  0x19  UR, the internal-resistance (Ri) output. Also calibrated: in the Ri calibration phase the
        program stores (reference - reading) in r13-0x2DDE and adds it afterwards, so its Ri
        (PID 0x1892, 0.039 ohm/bit) is 82.6 ohm + (UR - UR_cal) * ~129 ohm/V. The heater control
        drives that Ri towards its set point (heater full on above it, off below).
Element temperature: first order towards T_gas + HEAT_SPAN * duty (duty = the program's heater
output, PID 0x18DB / 32768: only read, the output stage and its enables are not touched); Ri
from an Arrhenius curve, 82.6 ohm at 750 C (LSU 4.2-like).
UA once hot: feedback on the program's own sensor lambda lamsoni_w (PID 0x1034, 1/4096) towards
the plant lambda, so the program's UA curve need not be known (start value 1.5 V + 1.25 V per
unit lambda above 1). Cold element: UA stays at 1.5 V.

Plant lambda: lambda = rl_w / rk_w * MIX - the program's own air charge (rl_w, PID 0x10B5; the
air model sets the HFM, so this is the bench's air) over its own relative fuel mass (rk_w,
PID 0x1133, what it injects), times a mixture error MIX (default 1.06, 6 % lean: injectors or
air meter off) so the lambda controller has something to correct. Fuel is read from RAM only.
Engine stopped / overrun (rk_w 0): lambda 3.0 (air).

Rear: narrowband (zirconia) on logical channel 0x07 (0x08 on P010BB00) (USHK, PID 0x102C, (x*1.33-51)/255 V). Cold:
0.45 V. Its element warms in WARM_REAR s after engine start (its heater, B_HSHE PID 0x102E, is
read for the report only). Hot: 0.1 V lean, 0.8 V rich, switching around lambda 1 of the gas
behind the catalyst (the front lambda through a CAT_TAU first-order lag, damped by OSC).
"""
import math

UA_CH, UR_CH, USHK_CH = 0x1C, 0x19, 0x07
USHK_CH_BY_PROGRAM = {'P010BB00': 0x08}      # found by a channel sweep (bbch): 0x07 elsewhere
PIDS = {'lamsoni': 0x1034, 'ua': 0x119E, 'ri': 0x1892, 'heater': 0x18DB, 'ushk': 0x102C,
        'rl': 0x10B5, 'rk': 0x1133, 'fr': 0x105B, 'frm': 0x1070, 'lamsons': 0x12BB,
        'B_LRS': 0x1048, 'B_HSHE': 0x102E, 'heater_at_temp': 0x1790, 'B_SBBVK': 0x1079}


class LambdaSensors:
    MIX = 1.06
    UR_CAL = 1.0                     # UR during the CJ125 Ri calibration (any value works)
    OHM_PER_V = 129.0
    RI_NOM, T_NOM, E_K = 82.6, 750.0, 6340.0
    HEAT_SPAN, TAU = 900.0, 4.0      # C at full duty above the gas, s
    T_GAS_IDLE = 300.0
    WARM_REAR, CAT_TAU, OSC = 20.0, 1.5, 0.5
    UA_GAIN = 0.4                    # V per lambda error per second

    def __init__(self, bus, qadc, cpu, program, cj125, mix=None, rpm_fn=None):
        import vcar
        self.b, self.q, self.cpu, self.cj = bus, qadc, cpu, cj125
        self.ids = vcar.identifier_ram(program)
        if mix is not None: self.MIX = mix
        self.rpm_fn = rpm_fn or (lambda: 0)
        self.ushk_ch = USHK_CH_BY_PROGRAM.get(program, USHK_CH)
        self.T = 20.0; self.ua = 1.5; self.lam = 3.0; self.lam_cat = 3.0
        self.run_s = 0.0; self.last = cpu.icount
        self.q.volts[UA_CH] = 1.5; self.q.volts[UR_CH] = 5.0; self.q.volts[self.ushk_ch] = 0.45

    def pid(self, name):
        e = self.ids.get(PIDS[name])
        if e is None: return None
        a, n, kind = e
        v = (self.b.rd8 if n == 1 else self.b.rd16)(a)
        return (v >> int(kind[3:])) & 1 if kind.startswith('bit') else v

    def ri(self):
        return self.RI_NOM * math.exp(self.E_K * (1.0 / (self.T + 273.15) - 1.0 / (self.T_NOM + 273.15)))

    def tick(self):
        now = self.cpu.icount; dt = (now - self.last) / 56_000_000; self.last = now
        if dt <= 0: return
        rpm = self.rpm_fn(); running = rpm > 300
        self.run_s = self.run_s + dt if running else 0.0
        # plant lambda from the program's own air and fuel
        rl, rk = self.pid('rl'), self.pid('rk')
        if running and rl and rk:
            self.lam = max(0.6, min(3.0, (rl * 0.75 / 32) / (rk * 3072 / 65536) * self.MIX))
        else:
            self.lam = 3.0
        # element temperature from the heater duty the program commands
        duty = min(1.0, (self.pid('heater') or 0) / 32768.0)
        t_gas = self.T_GAS_IDLE if running else 20.0
        self.T += (t_gas + self.HEAT_SPAN * duty - self.T) * min(1.0, dt / self.TAU)
        cal = bool(self.cj.reg1 & 0x04)
        if cal:
            self.q.volts[UA_CH] = 1.5; self.q.volts[UR_CH] = self.UR_CAL
        else:
            self.q.volts[UR_CH] = max(0.0, min(5.0, self.UR_CAL + (self.ri() - self.RI_NOM) / self.OHM_PER_V))
            if self.T > 600.0:
                li = self.pid('lamsoni')
                if li is not None:
                    err = self.lam - li / 4096.0
                    self.ua = max(0.2, min(4.8, self.ua + self.UA_GAIN * err * dt * 10))
                self.q.volts[UA_CH] = self.ua
            else:
                self.ua = 1.5 + 1.25 * (self.lam - 1.0); self.q.volts[UA_CH] = 1.5
        # rear narrowband behind the catalyst
        target = 1.0 + self.OSC * (self.lam - 1.0) if running else self.lam
        self.lam_cat += (target - self.lam_cat) * min(1.0, dt / self.CAT_TAU)
        if running and self.run_s > self.WARM_REAR:
            v = 0.1 + 0.7 / (1.0 + math.exp((self.lam_cat - 1.0) * 150.0))
        else:
            v = 0.45
        self.q.volts[self.ushk_ch] = v

    def row(self):
        out = dict(lambda_plant=round(self.lam, 3), lambda_cat=round(self.lam_cat, 3), lsu_temp_c=round(self.T),
                   ua_v=round(self.q.volts[UA_CH], 3), ur_v=round(self.q.volts[UR_CH], 3),
                   ushk_v=round(self.q.volts[self.ushk_ch], 3), cj125_reg1='0x%02X' % self.cj.reg1)
        for k in PIDS: out[k] = self.pid(k)
        return out
