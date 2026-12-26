"""Warm-up model for the ME9 bench: coolant temperature from a cold start, rising with the air
the engine takes in (opt-in: enginerun.py --warmup START_C[:SPEEDUP]).

Sensor: the coolant NTC on QADC logical channel 0x03 (enginerun.IDLE_VOLTS: 0.6 V = 96 C). The
voltage starts from an NTC model (2.5 kOhm at 20 C, beta 3450 K, pull-up 1.54 kOhm to 5 V, chosen
so 96 C gives 0.6 V) and, once the program has read it for a while, is trimmed by feedback on the
program's own low-pass input TMOTVT (PID 0x10D9, x*0.75-48 C), so the program's linearisation
curve need not be known.

Engine: dT/dt = SPEEDUP * (HEAT * ml / ML_IDLE - LOSS * (T - T_AMB) - THERMO * max(0, T - T_OPEN))
with ml the air the bench's air model sends through the HFM (AirPath.ml, msdk_w units), so the
engine warms faster under load. At SPEEDUP 1 an idling engine goes from 20 to 80 C in about
8 minutes; SPEEDUP > 1 compresses that for short runs (the programs' own temperature models then
see a fast warm-up; see the notes in ME9_P010E500.md). Assumed numbers, not measured.

States read back each second (by PID, vcar.identifier_ram): B_ST, B_STEND, B_WKS (cold restart),
B_WST, B_KH (catalyst heating), lamkh_w, post-start torque increase (0x1415), B_FONTM, B_WUC,
TMST, TMOT, TKATM.
"""
import math

COOL_CH = 0x03
STATES = {'B_ST': 0x1062, 'B_STEND': 0x1063, 'B_WKS': 0x1055, 'B_WST': 0x1053, 'B_KH': 0x1044,
          'LAMKH_W': 0x15B0, 'post_start_torque': 0x1415, 'B_FONTM': 0x10F4, 'B_WUC': 0x11ED,
          'TMST': 0x1056, 'TMOT': 0x1018, 'TMOTLIN': 0x10D8, 'TKATM': 0x10A2, 'TNST_W': 0x12C6,
          'B_LRS': 0x1048, 'B_SBBVK': 0x1079}


def ntc_volts(t_c, r20=2500.0, beta=3450.0, rp=1540.0):
    r = r20 * math.exp(beta * (1.0 / (t_c + 273.15) - 1.0 / 293.15))
    return 5.0 * r / (r + rp)


class Warmup:
    HEAT, LOSS, THERMO = 0.15, 0.0005, 0.08      # C/s at idle air, 1/s, 1/s
    ML_IDLE = 750.0
    T_AMB, T_OPEN = 20.0, 90.0
    SETTLE = 2 * 56_000_000                        # no feedback in the first 2 s (key-on, crank)

    def __init__(self, bus, qadc, cpu, program, start_c=20.0, speedup=1.0, air=None, dt=0.001):
        import vcar
        self.b, self.q, self.cpu, self.air, self.dt = bus, qadc, cpu, air, dt
        self.T = float(start_c); self.T_AMB = min(self.T_AMB, self.T) if start_c < 20 else self.T_AMB
        self.speedup = speedup
        ids = vcar.identifier_ram(program)
        self.ids = ids
        self.a_vt = ids.get(0x10D9, (None,))[0]
        self.v = ntc_volts(self.T)
        self.q.volts[COOL_CH] = self.v
        self.running = lambda: True

    def tick(self):
        ml = (self.air.ml if self.air is not None and self.air.ml else self.ML_IDLE)
        rpm_on = self.cpu_rpm() > 300
        heat = self.HEAT * ml / self.ML_IDLE if rpm_on else 0.0
        dT = heat - self.LOSS * (self.T - self.T_AMB) - self.THERMO * max(0.0, self.T - self.T_OPEN)
        self.T += dT * self.speedup * self.dt
        v0 = ntc_volts(self.T)
        if self.a_vt is not None and self.cpu.icount > self.SETTLE:
            got = self.b.rd8(self.a_vt) * 0.75 - 48.0
            if -40 < got < 140:                    # trim: the program reads colder -> lower volts
                self.trim = getattr(self, 'trim', 0.0) + (got - self.T) * 0.0005 * min(1.0, self.dt / 0.01)
                self.trim = max(-0.5, min(0.5, self.trim))
        self.v = max(0.1, min(4.9, v0 + getattr(self, 'trim', 0.0)))
        self.q.volts[COOL_CH] = self.v

    rpm_fn = None
    def cpu_rpm(self):
        return self.rpm_fn() if self.rpm_fn else 1000.0

    def states(self):
        out = {}
        for k, pid in STATES.items():
            if pid not in self.ids: continue
            a, n, kind = self.ids[pid]
            v = (self.b.rd8 if n == 1 else self.b.rd16)(a)
            if kind.startswith('bit'): v = (v >> int(kind[3:])) & 1
            out[k] = v
        return out
