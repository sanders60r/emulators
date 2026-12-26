"""
Air path for the ME9 bench: the HFM (hot-film air mass meter) follows the throttle.

Without it the HFM sits at a fixed 1.5 V (about 21 kg/h) whatever the throttle does. With the
moving throttle of dve.py the program then opens the throttle wide (its idle and overrun control
sees too little air), while the program's own throttle model (msdk_w) says far more air is going
through than the HFM reports; P010E300, P010G210 and P010BB00 then set "monitoring of the
function" (torque monitoring).

The engine here is the program's own calibration: the air that goes through the throttle is
what the program's throttle model computes for the measured angle and the pressure ratio,
without its HFM adaptation (msdk_w / fkmsdk_w * 1.0, fkmsdk_w = 16384 is 1.0). That air is
filtered with the intake's time constant and sent out as the HFM voltage:

  - MSHFMU (ME7 name MLHFM), the HFM voltage -> mass flow curve, is found by its code: the fast
    HFM sampling routine (P010E300 0x11D964) does
        rlwinm rA,rU,29,19,31 / cmpwi rA,0x7F / ble / lha rA,-X(r2) / b / addi r3,r2,-T
    i.e. 129 signed words at r2 - T, index = 10-bit HFM count >> 3, linear between points.
    The voltage for a mass flow is that curve inverted.
  - After the curve the program multiplies by its HFM correction (KFKHFM) and averages; the
    ratio mshfm_w / curve(count) is learned slowly and divided out, so the program's mshfm_w
    comes out at the wanted flow.

msdk_w, fkmsdk_w and mshfm_w are read at the addresses in each program's logging file
(ME9_Logging_Library, confirmed with the engine running); for programs with no logging file
(P020G200, PS50F100) at the addresses xport.py carried from the P1 programs (chanmap.py). This is a bench plant made from the
program's own throttle model, not a physical engine: good enough to keep the monitoring paths
quiet and the air channels moving, not a source of real air-mass values.
"""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HFM_CH = 0x16          # QADC logical channel of the HFM (enginerun.IDLE_VOLTS)
VREF = 5.0


def find_mshfmu(flash):
    """Offset T of MSHFMU below r2 (table at r2 - T), from the sampling routine's code."""
    n = min(len(flash), 0x200000)
    for a in range(0, n - 24, 4):
        w = struct.unpack_from('>6I', flash, a)
        # rlwinm rA,rU,29,19,31
        if w[0] >> 26 != 21 or (w[0] >> 11) & 31 != 29 or (w[0] >> 6) & 31 != 19 or (w[0] >> 1) & 31 != 31:
            continue
        ra = (w[0] >> 16) & 31
        if w[1] != (0x2C000000 | ra << 16 | 0x7F): continue            # cmpwi rA,0x7F
        if w[2] >> 16 != 0x4081: continue                               # ble
        if w[3] >> 26 != 42 or (w[3] >> 16) & 31 != 2: continue        # lha rA,d(r2)
        if w[4] >> 26 != 18: continue                                   # b
        if w[5] >> 26 != 14 or (w[5] >> 16) & 31 != 2: continue        # addi r3,r2,d
        d = w[5] & 0xFFFF
        return d - 0x10000 if d & 0x8000 else d
    return None


class AirPath:
    TAU = 0.05             # intake filling, s
    TAU_RATIO = 0.5        # learning of the program's HFM correction, s

    def __init__(self, bus, qadc, cpu, flash, program, dt=0.001):
        import chanmap
        self.b, self.q, self.cpu, self.f, self.dt = bus, qadc, cpu, flash, dt
        C = chanmap.addresses(program)        # logging file, or xport votes (P020G200, PS50F100)
        self.a_msdk, self.a_fk, self.a_ml = C['msdk_w'], C['fkmsdk_w'], C['mshfm_w']
        self.d = find_mshfmu(flash)
        if self.d is None: raise ValueError('MSHFMU sampling code not found in %s' % program)
        self.tab = None
        self.ml = None          # filtered air mass, msdk_w units
        self.ratio = 1.0
        self.count = None

    def table(self):
        r2 = self.cpu.r[2] & 0xFFFFFFFF
        if not r2: return None
        a = ((r2 + self.d) & 0xFFFFFFFF) & 0x1FFFFF          # flash is mirrored: image offset
        if a + 258 > len(self.f): return None                # base in the top bytes: not a table yet, retry
        t = [struct.unpack_from('>h', self.f, a + 2 * i)[0] for i in range(129)]
        if any(t[i + 1] < t[i] for i in range(128)): return None   # not monotonic: not ready
        return t

    def curve(self, c):
        i = min(c >> 3, 127); fr = c & 7 if c >> 3 <= 127 else 8
        return self.tab[i] + (self.tab[i + 1] - self.tab[i]) * fr / 8.0

    def inverse(self, v):
        t = self.tab
        if v <= t[0]: return 0
        for i in range(128):
            if t[i + 1] >= v:
                span = t[i + 1] - t[i]
                return min(1023, int(round(8 * i + (8 * (v - t[i]) / span if span else 0))))
        return 1023

    def tick(self):
        if self.tab is None:
            self.tab = self.table()
            if self.tab is None: return
        msdk = self.b.rd16(self.a_msdk)
        fk = self.b.rd16(self.a_fk) or 16384
        want = msdk * 16384.0 / fk
        if self.ml is None: self.ml = want
        self.ml += (want - self.ml) * min(1.0, self.dt / self.TAU)
        if self.count is not None:
            c = self.curve(self.count)
            got = self.b.rd16(self.a_ml)
            if c > 20 and got > 20:
                r = max(0.5, min(2.0, got / c))
                self.ratio += (r - self.ratio) * min(1.0, self.dt / self.TAU_RATIO)
        self.count = self.inverse(self.ml / self.ratio)
        self.q.volts[HFM_CH] = self.count * VREF / 1023.0


PVDK_CH = 0x1E         # QADC logical channel: pressure upstream of the throttle (boost)


class Boost:
    """Turbo and wastegate: the pressure upstream of the throttle (pvdk) from the air mass and
    the program's wastegate duty.

    The duty is the program's final boost-valve duty ldtvm (byte, 0-255), read at its logging-
    file address. The hardware output it goes to (output channel 5, MIOS PWM SM1 0x706008 on
    P010E500, via 0x140FAC -> 0x28334) stays at 0 % on this bench: the program holds it off while
    its flag r13-0x586A is set, which a power-down state machine (0xB71A0, digital input 8 =
    MIOS MPIO bit 3) sets on the bench. Until that is modelled the duty is taken from RAM.

    Boost above ambient, steady state:
        (SPRING + GAIN * duty) * min(1, ml / ML_FULL) ** 1.5 * spool      [hPa, ml in kg/h]
    with spool = 0 below N_SPOOL rpm rising to 1 at N_SPOOL + N_FULL, and a first-order lag TAU.
    Without the rpm term the model made boost at 800 rpm with the pedal down (and while
    cranking), which P010C900 / CA10 / BB00 / D600 read as implausible (pvdk/pu above their
    rpm curve, e.g. P010E300 0x12D3C0 bit 4) and set SFPDSL / sfppvdr.
    SPRING is the boost with the valve shut (duty 0: the
    wastegate opens on its spring), GAIN what full duty adds. Plausible numbers for a 2.5 T,
    not measured ones.
    The sensor voltage is found by feedback on the program's own reading (pvdkds_w), so its
    scaling (P010E500: 656 hPa/V - 56; P010C900/BB00: 539 hPa/V - 12, measured here) need not
    be known per program.

    Status (15 Dec 2026): on by default (Me9Car(boost=False) / ME9_BOOST=0 to leave it out).
    The boost follows the program's target (enginerun profile 250/1200/800/800/2000@30/
    3000@45/3000@60/4000@60/3000/800/800, 4000 rpm / 60 %: P010E500 1500 hPa against plsol
    1467, P010CA10 1874 / 1837), the boost controller's channels (ldtvm, lditv_w, ldimxr_w ...)
    move, and none of the 8 programs sets a fault the bench without it does not set, idle or
    that profile. Three things made that so: no feedback in the first second (key-on), none on
    the 1013 hPa substitute, and boost that depends on engine speed and blows down fast.
    Open: the program's own output to the valve (the 0x586A hold above); the duty is read
    from RAM instead.
    """
    SPRING, GAIN, ML_FULL = 250.0, 1000.0, 450.0
    TAU, TAU_DOWN = 0.4, 0.03    # spool up / blow down [s]
    SUBST = 1013.0               # hPa the programs put in when they reject the sensor
    P_AMB = 1010.0
    N_SPOOL, N_FULL = 1500.0, 1500.0   # no boost below 1500 rpm, full spool from 3000 rpm
    SETTLE = 56_000_000          # CPU clocks (1 s at me9hw.CPU_HZ) before the feedback starts

    def __init__(self, bus, qadc, air, program, dt=0.001):
        import chanmap
        self.b, self.q, self.air, self.dt = bus, qadc, air, dt
        C = chanmap.addresses(program)
        self.a_duty, self.a_p, self.a_n = C['ldtvm'], C['pvdkds_w'], C['nmot_w']
        self.boost = 0.0
        self.v = qadc.volts.get(PVDK_CH, 1.7)
        self.target = self.P_AMB

    def tick(self):
        duty = self.b.rd8(self.a_duty) / 255.0
        ml = (self.air.ml or 0.0) / 10.0                       # kg/h
        rpm = self.b.rd16(self.a_n) / 4.0
        spool = max(0.0, min(1.0, (rpm - self.N_SPOOL) / self.N_FULL))
        want = (self.SPRING + self.GAIN * duty) * min(1.0, ml / self.ML_FULL) ** 1.5 * spool
        tau = self.TAU if want > self.boost else self.TAU_DOWN
        self.boost += (want - self.boost) * min(1.0, self.dt / tau)
        self.target = self.P_AMB + self.boost
        got = self.b.rd16(self.a_p) / 25.6
        if self.air.cpu.icount < self.SETTLE: return            # key-on: the word is not yet the
                                                                # sensor's; feeding back on it drove
                                                                # the voltage to a limit -> SFPDSL
        if 700 < got < 3500 and abs(got - self.SUBST) > 0.5:     # a real reading, not the substitute
                                                                # (feeding back on that ran the voltage
                                                                # to 4.8 V)
            self.v += (self.target - got) / 600.0 * min(1.0, self.dt / 0.05)
        self.v = max(0.5, min(4.8, self.v))
        self.q.volts[PVDK_CH] = self.v


def attach(car, boost=False):
    """Add the air path (and the turbo) to a vcar.Me9Car."""
    a = AirPath(car.b, car.qadc, car.cpu, car.f, car.program)
    car.eng.ticks.append(a.tick)
    if boost:
        t = Boost(car.b, car.qadc, a, car.program)
        car.eng.ticks.append(t.tick); a.turbo = t
    return a
