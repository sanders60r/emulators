"""
Electronic throttle (DV-E) for the ME9 bench: the motor the program drives and the two
potentiometers it reads back. Without it the pots sit still, the position controller saturates
and the program sets "DV-E position deviation" (P010E500 path 0x24, 0x802640) about 2 s after
key-on; the return-spring check and the adaptation cannot run either.

What the program drives (P010E500, found in its PWM output routine 0x290C0 and its channel
table 0x7F9E70; the same routine in the other P1 programs):
  - MPWMSM4 (0x306020 + B): the H-bridge PWM, period 4000 counts (2 kHz). SCR POL is set, so
    the routine writes PULR = PER * (1 - duty); duty = 1 - PULR / PER while SCR EN (0x0800) is
    set, 0 otherwise.
  - MPIOSM data bit 2 (0x306100 + B): direction. Set = closing (the routine sets it for a
    negative duty), clear = opening.
  - MPIOSM data bit 1: H-bridge disable, active high (corrected 16 Dec 2026). Logical output 8
    (table 0xF5069 entry 08 02 01 01). The monitoring state machine sets it while its failed-
    exchange count is >= 5 (0xD1CB0); otherwise 0x1291BC copies r13-0x5AD3 = r13-0x5AD0
    ("disable DV-E power stage by the function processor", 0x129D04: set on a deactivation
    request r13-0x5ABB, e.g. step 2 of the return-spring check). Read as an enable before, the
    model drove the blade exactly when the program had switched the bridge off: the spring check
    at key-on timed out, the program kept the bridge off afterwards (limp-home) and the model
    still followed the PWM. No drive while the bit is set or the pin is not yet an output.
The throttle (angle a in % of travel above the lower mechanical stop) is second order: motor
torque GAIN * u (u = +-duty) against the return spring around the limp-home position a_lh
(P010E500 learns 13.1 %, 0x7FD150) and damping, 8 Hz / zeta 0.8, stopped at 0 and 100 %. A
first-order (massless) blade made the program's position controller flip between +100 % and
-100 % every millisecond; with inertia it settles (65 % asked, 64-65 % held on P010E500).
What it reads (QADC logical channels, as enginerun.IDLE_VOLTS):
  0x01 pot 1 = U1_0 + S * a        (rises when opening; 0x02 on P010BB00, found by giving
                                    every channel its own voltage)
  0x15 pot 2 = U2_0 - S * a        (falls when opening)
  0x18 pot 1 through the amplifier = AMP_GAIN * (pot 1 - AMP_ZERO), clamped to 0..5 V
U1_0 / U2_0 are the voltages the program learned at the lower stop (0.76 V / 4.18 V on
P010E500: 0x8045F8 / 0x8045F9, x * 5 / 256); S = 0.045 V/% makes the program's own angle from
pot 1 (0x804609) read what this model holds.

Status (15 Dec 2026, all 8 P1 programs, enginerun --can feed): "DV-E position deviation" is
gone on all 8 and nothing resets. With the throttle alone the program opened it wide (the HFM
stayed at 1.5 V) and P010E300, P010G210 and P010BB00 set "monitoring of the function"; with the
air path (air.py: the HFM follows the program's throttle model) no fault is added on any of the
8. Both are on by default: Me9Car(..., throttle=False) / air=False, or ME9_THROTTLE=0 /
ME9_AIR=0 for enginerun.py, turn them off.
"""

B = 0x400000          # this bench's internal register base offset (IMMR): MIOS at 0x706000


class Throttle:
    PWM = B + 0x306020          # MPWMSM4: PER, PULR, CNTR, SCR
    MPIO = B + 0x306100         # MPIOSM data register
    DIR_BIT, EN_BIT = 0x0004, 0x0002
    ENABLE_ACTIVE_LOW = True    # MPIOSM bit 1 high = H-bridge disabled (see the module notes)
    U1_0, U2_0, S = 0.76, 4.18, 0.0385
    A_LH = 13.1                 # limp-home position, % above the lower stop
    GAIN = 120.0                # % of travel per unit duty
    HZ, ZETA = 8.0, 0.8         # natural frequency, damping
    AMP_GAIN, AMP_ZERO = 4.16, 0.0          # P010E500's learned gain 0x7FA9FE = 0x429 / 256

    CHANNELS = {'P010BB00': (0x02, 0x15, 0x18)}    # older hardware: pot 1 on 0x02 (0x01 = ambient)
    # Lower-stop sensor voltages per throttle body, from the program's defaults for an unlearned
    # adaptation (r13-0x51E2 / -0x51D4 on PS50F100, 4096 counts = 5 V: 508 and 3588; P010E500's
    # 632 / 3430 are U1_0 / U2_0). The return-spring check at key-on compares the blade against
    # these, so a body that does not match fails it and the throttle is never adapted.
    ZERO = {'PS50F100': (0.62, 4.38)}

    def __init__(self, bus, qadc, dt=0.001, program=''):
        self.b, self.q, self.dt = bus, qadc, dt
        self.ch = self.CHANNELS.get(program, (0x01, 0x15, 0x18))
        if program in self.ZERO: self.U1_0, self.U2_0 = self.ZERO[program]
        self.a = self.A_LH; self.v = 0.0
        import math
        self.w = 2 * math.pi * self.HZ
        self.log = []
        self.publish()

    def duty(self):
        scr = self.b.rd16(self.PWM + 6)
        if not scr & 0x1000: return 0.0          # pin not an output
        per = self.b.rd16(self.PWM) or 1
        d = 1.0 - self.b.rd16(self.PWM + 2) / per
        return max(0.0, min(1.0, d))

    def drive(self):
        io = self.b.rd16(self.MPIO)
        if self.ENABLE_ACTIVE_LOW == (io & self.EN_BIT != 0): return 0.0
        if not self.b.rd16(self.MPIO + 2) & self.EN_BIT: return 0.0     # pin not driven yet
        d = self.duty()
        return -d if io & self.DIR_BIT else d

    def tick(self):
        """Second order: the motor torque (G * u) against the return spring (around a_lh) and
        damping; w and zeta give the motor and blade inertia, so a 1 ms pulse barely moves it."""
        u = self.drive()
        w = self.w
        acc = w * w * (self.A_LH + self.GAIN * u - self.a) - 2 * self.ZETA * w * self.v
        self.v += acc * self.dt
        self.a += self.v * self.dt
        if self.a <= 0.0: self.a, self.v = 0.0, max(0.0, self.v)
        if self.a >= 100.0: self.a, self.v = 100.0, min(0.0, self.v)
        self.publish()

    def publish(self):
        p1 = self.U1_0 + self.S * self.a
        p2 = self.U2_0 - self.S * self.a
        amp = max(0.0, min(5.0, self.AMP_GAIN * (p1 - self.AMP_ZERO)))
        c1, c2, ca = self.ch
        self.q.volts.update({c1: p1, c2: p2, ca: amp})


def attach(car):
    """Add the throttle to a vcar.Me9Car (or anything with .b, .qadc and .eng.ticks)."""
    t = Throttle(car.b, car.qadc, program=getattr(car, 'program', ''))
    car.eng.ticks.append(t.tick)
    return t
