"""Exhaust sensors of a warm-running engine for the 2 MB Denso ECUs (13A200, 3E10, 13T300), opt-in:
afsensor.attach(chip) (ecu2a.Ecu(..., plant=True), prove2a.py). Emulated physics, nothing read from a car.

What the ECU does with them (13A200 code; the 3E10 and 13T300 use the same inputs and outputs):
- Front wideband (Denso A/F sensor, one bank). Pump-current voltage on AN6: the program's current is
  (V - 2.2) * 1.54 mA/V (A/D sweep against OBD PID 34). Element impedance on AN7: the program reads
  the channel (0x2BE66, channel word 0x0007 at 0x31BA8) and computes Z = 200 * (V - 0.8) / (6.3 - V)
  ohm, clamped to 0..700 (0x2BE66-0x2BEB8, constants at 0x2C004.. and 0x1E6EF4..). With AN7 at 0 V
  Z reads 0 ohm (a short): the sensor's fault flag (FFF9376C) stays set and it never becomes active.
  Active (FFF9376A) needs Z <= 87 ohm (cal 0x1E6500, 5 ohm hysteresis) and a steady signal
  (0xEC140). Lambda feedback (FFF8FD9B, 0xB9A86 onwards) needs that, then a delay (FFF8FD88) that
  only runs down once the sensor is active, plus the program's own speed / load / temperature limits.
- Heater: ATU-III timer E subblock 3 channel 0 (output 0x508, duty in % at FFF8898C, written through
  0x71D10 -> 0x2F448). The program regulates Z with it and scales the duty with battery voltage.
  Its drive line is read back on timer C TIOC21 (TIORC2 = 0x4664: input capture, falling edge; the
  front heater monitor 0x77FD4 via 0x2A048 -> 0x26B44, descriptor 0x30FD0 index 9, counts a fault
  while TSRC2 bit 1 stays clear: P0031). Until 17 Dec nothing gave those edges.
  The heater leaves preheat (mode FFF92234 = 1, about 8 % duty) only once the program's exhaust
  estimate FFF921E4 runs (0xD797C), which needs FFF92120 (0xD70C8): engine running and a steady
  cam-1 angle (prove2a.CAMS_2A explains why the older CAMS never gave one).
- Sensor terminals: the ECU reads both A/F terminals through the RSPI B output-driver IC's analog
  multiplexer (spiic.py, inputs 4 and 5, out on AN26) and compares them with about 0.4..4.7 V
  (monitor 0x97E0E, FFF93704 / FFF9370C): 0 V there is P0131.
- Rear narrowband (zirconia) behind the catalyst on AN21 (OBD PID 15: V = count * 5 / 4096); its
  heater is timer E subblock 2 channel 2 (output 0x509, duty at FFF88654).

The model (first order, like me9/lambdasens.py for the ME9 bench):
- Element temperature T -> T_gas + K_HEAT * P, time constant TAU; P = duty * Vbatt^2 / R_HEATER,
  with duty = the timer E channel's duty / cycle registers as the program set them (read only; the
  outputs and their enables are not touched) and Vbatt from AN14 (20 V full scale).
- Impedance Z(T): Arrhenius, Z_NOM ohm at T_NOM, put on AN7 by inverting the program's formula.
- Plant lambda: the engine's own mixture error MIX corrected by the program's own fuel trims (it
  applies them to the injection quantity): lambda = MIX / (STFT * LTFT). Read from RAM only; nothing
  is written to RAM and the injection outputs are not modelled. Engine not turning: 3.0 (air).
- Pump current: cold element, 0 mA (2.2 V, as when the cell is not pumping). Hot (Z <= Z_ACTIVE):
  AN6 moves until the program's own lambda (the PID 34 variable) equals the plant lambda, so the
  program's current-to-lambda curve need not be known.
- Rear: cold (its own heater, same first-order model) 0.45 V; hot, 0.1 V lean to 0.8 V rich around
  lambda 1 of the gas behind the catalyst (front lambda through a CAT_TAU lag, damped by OSC).
- Heater drive read-back: one falling edge on TIOC21 per PWM cycle of the heater channel while its
  duty is neither 0 nor 100 % (heater_feedback; atu3.TimerC.edge does the capture).
- Terminals: TERM_P / TERM_N (the program's own bias, 2.6 V / 2.2 V at 0x6FD70 / 0x6FD74) on the
  multiplexer inputs 4 / 5.
Result (13A200, AN18 = 560, prove2a.CAMS_2A): heater out of preheat at 4 s, sensor active at 6 s,
P0031 / P0131 no longer set. Lambda feedback still stays off: the program holds all six cylinders in
fuel cut while the immobiliser's flag FFF8C2CE is 0 (out of scope, not touched; o2live2a.py).
"""
import math, struct

AN_IP, AN_REF, AN_Z, AN_BATT, AN_REAR = 6, 10, 7, 14, 21
HEAT_FRONT, HEAT_REAR = (3, 0), (2, 2)          # timer E (subblock, channel)
HEAT_FRONT_FB = (2, 1)                          # timer C (subblock, channel): the front heater's drive line read back
# the program's own variables, read for the plant (PID 34 lambda, short / long term fuel trim)
RAM = {'13A200': dict(lam=0xFFF9372C, stft=0xFFF8FEC8, ltft=0xFFF8C204),
       '3E10': dict(lam=0xFFF94A44, stft=0xFFF911E0, ltft=0xFFF8D51C),
       '13T300': dict(lam=0xFFF93824, stft=0xFFF8FFB4, ltft=0xFFF8C234)}


def counts(v): return max(0, min(4095, int(round(v / 5.0 * 4095))))


class AFSensors:
    MIX = 1.03                         # 3 % lean: injectors / air meter off, for the controller to correct
    R_HEATER, K_HEAT, TAU = 3.0, 18.0, 5.0       # ohm, C per W above the gas, s
    Z_NOM, T_NOM, E_K = 30.0, 750.0, 6340.0      # ohm at C; Arrhenius constant, K
    Z_ACTIVE = 87.0
    T_GAS_RUN, T_GAS_STOP = 350.0, 20.0
    REAR_R, REAR_K, REAR_TAU, REAR_HOT = 6.0, 25.0, 8.0, 350.0
    CAT_TAU, OSC = 1.5, 0.5
    IP_GAIN = 0.6                      # V per unit lambda error per second
    DT = 0.001                         # s between updates
    lumped = True                      # tick() only adds up .acc until .per: the C loop may call it once for several slices
    TERM_P, TERM_N = 2.6, 2.2          # V, sensor terminals (mux inputs 4 / 5)

    def __init__(self, bus, build, mix=None):
        self.bus = bus; self.b = bus.board; self.ram_at = RAM[build]
        if mix is not None: self.MIX = mix
        self.T = 20.0; self.Tr = 20.0; self.lam = 3.0; self.lam_cat = 3.0; self.vip = 2.2
        self.acc = 0; self.per = int(bus.pclk_hz * self.DT); self.fb_phase = 0.0; self.fb_edges = 0
        self.b.analog[AN_REF] = counts(2.5); self.b.analog[AN_IP] = counts(2.2)
        self.b.analog[AN_Z] = counts(4.99); self.b.analog[AN_REAR] = counts(0.45)
        # the sensor's two terminals, read back by the ECU through the RSPI B IC's multiplexer
        # (spiic.py, inputs 4 and 5): with the sensor connected and its wiring sound they sit at the
        # bias the ECU's drive stage applies, the program's own 2.6 V and 2.2 V (0x6FD70 / 0x6FD74 on
        # 13A200). 0 V there is a wire shorted to ground (P0131).
        if not hasattr(self.b, 'mux_in'): self.b.mux_in = {}
        self.b.mux_in.update({4: self.TERM_P, 5: self.TERM_N})

    def f32(self, a):
        o = a - 0xFFF80000
        return struct.unpack('>f', bytes(self.bus.ram[o:o + 4]))[0]

    def duty(self, sub_ch):
        n, m = sub_ch; te = self.bus.atue
        cyc = te.crld[n][m] or te.cyl[n][m]
        return max(0.0, min(1.0, te.drld[n][m] / cyc)) if cyc > 1 else 0.0

    def pwm_period_s(self, sub_ch):
        """seconds per PWM cycle of a timer E channel as the program set it up, or None if it is not
        running"""
        n, m = sub_ch; te = self.bus.atue
        d = te.period(n); cyc = te.crld[n][m] or te.cyl[n][m]
        if d is None or not (te.sstr[n] >> m & 1) or cyc <= 1: return None
        return d * cyc / self.bus.pclk_hz

    def heater_feedback(self, dt):
        """The front heater's drive line, read back by the ECU on timer C input TIOC21 (input capture,
        falling edge; the program's heater monitor counts a fault while no capture is seen). The heater
        is a low-side switch: its drive line sits at battery voltage while the switch is off and falls
        to ground when the ECU's PWM output turns it on, so a working circuit gives one falling edge
        per PWM cycle whenever the duty is neither 0 nor 100 %. Nothing is given at 0 / 100 % duty."""
        per = self.pwm_period_s(HEAT_FRONT); du = self.duty(HEAT_FRONT)
        if per is None or not 0.0 < du < 1.0:
            self.fb_phase = 0.0; return
        self.fb_phase += dt
        while self.fb_phase >= per:
            self.fb_phase -= per
            self.bus.atuc.edge(*HEAT_FRONT_FB, rising=False)
            self.fb_edges += 1

    def z(self, T):
        return self.Z_NOM * math.exp(self.E_K * (1.0 / (T + 273.15) - 1.0 / (self.T_NOM + 273.15)))

    def running(self):
        return self.bus.engine.wheel.rpm > 300

    def tick(self, pclk):
        self.acc += pclk
        if self.acc < self.per: return
        dt = self.acc / self.bus.pclk_hz; self.acc = 0
        run = self.running(); vb = self.b.analog[AN_BATT] * 20.0 / 4095
        t_gas = self.T_GAS_RUN if run else self.T_GAS_STOP
        self.heater_feedback(dt)
        # front element
        p = self.duty(HEAT_FRONT) * vb * vb / self.R_HEATER
        self.T += (t_gas + self.K_HEAT * p - self.T) * min(1.0, dt / self.TAU)
        z = min(700.0, self.z(self.T))
        self.b.analog[AN_Z] = counts(min(4.99, (6.3 * z + 160.0) / (200.0 + z)))
        # plant lambda from the program's own trims
        if run:
            st, lt = self.f32(self.ram_at['stft']), self.f32(self.ram_at['ltft'])
            ok = lambda x: x == x and 0.5 < x < 1.5
            self.lam = max(0.6, min(3.0, self.MIX / ((st if ok(st) else 1.0) * (lt if ok(lt) else 1.0))))
        else:
            self.lam = 3.0
        if z <= self.Z_ACTIVE:
            li = self.f32(self.ram_at['lam'])
            if li == li and 0.3 < li < 5.0:
                self.vip = max(0.2, min(4.8, self.vip + self.IP_GAIN * (self.lam - li) * dt * 10))
        else:
            self.vip = 2.2
        self.b.analog[AN_IP] = counts(self.vip)
        # rear narrowband
        pr = self.duty(HEAT_REAR) * vb * vb / self.REAR_R
        self.Tr += (t_gas + self.REAR_K * pr - self.Tr) * min(1.0, dt / self.REAR_TAU)
        target = 1.0 + self.OSC * (self.lam - 1.0) if run else self.lam
        self.lam_cat += (target - self.lam_cat) * min(1.0, dt / self.CAT_TAU)
        v = 0.1 + 0.7 / (1.0 + math.exp((self.lam_cat - 1.0) * 150.0)) if self.Tr > self.REAR_HOT else 0.45
        self.b.analog[AN_REAR] = counts(v)

    def row(self):
        return dict(af_temp_c=round(self.T), af_z_ohm=round(min(700.0, self.z(self.T)), 1),
                    heater_duty=round(self.duty(HEAT_FRONT), 3), rear_temp_c=round(self.Tr),
                    rear_heater_duty=round(self.duty(HEAT_REAR), 3), lambda_plant=round(self.lam, 4),
                    lambda_cat=round(self.lam_cat, 4), vip=round(self.vip, 3))


def build_of(program):
    for k in RAM:
        if k in program: return k
    raise ValueError('no A/F sensor wiring known for %s' % program)


def attach(car, mix=None):
    """car: dcar2a.DensoCar2A. Adds the sensors to its bus; returns them."""
    s = AFSensors(car.chip.bus, build_of(car.program), mix)
    car.chip.bus.plants.append(s)
    return s
