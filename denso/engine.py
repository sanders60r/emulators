"""A turning engine for the emulated SH7058 Denso ECUs: crank and cam signals into the ATU-II
timer inputs (sh7058hw.c eng_*: channel 10 TI10, channel 0 TI0A-D captures, channel 9 TI9A-F
event counters). The wheel, the cam edges and which timer inputs each signal reaches are set here.

    eng = Engine(car)                       car: dcar.DensoCar
    eng.wheel(teeth=60, missing=2)
    eng.route(crank='TI10', cams=[('TI9C TI0B', [a0, a1, ...]), ...])   cam toggle angles, 0-720
    eng.rpm(750)
Emulated: an idealised wheel (equal teeth, no jitter); not read from a car.
"""
import ctypes
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import periph

IN = {'TI10': 1, 'TI0A': 2, 'TI0B': 4, 'TI0C': 8, 'TI0D': 16}
IN.update({'TI9' + 'ABCDEF'[k]: 32 << k for k in range(6)})


def bits(spec):
    return sum(IN[x] for x in spec.split()) if spec else 0


class Engine:
    def __init__(self, car):
        self.car = car
        self.hw = car.cpu.hw
        self.hw.eng_pclk_hz = float(periph.PCLK)

    def wheel(self, teeth=60, missing=2):
        self.hw.eng_teeth = teeth; self.hw.eng_missing = missing

    def route(self, crank='TI10', cams=()):
        self.hw.eng_route[0] = bits(crank)
        self.hw.eng_ncam = len(cams)
        for s, (spec, edges) in enumerate(cams):
            self.hw.eng_route[1 + s] = bits(spec)
            self.hw.eng_ncamedge[s] = len(edges)
            for e, a in enumerate(edges): self.hw.eng_camedge[s][e] = float(a)

    def rpm(self, r):
        self.hw.eng_rpm = float(r); self.hw.eng_on = 1 if r > 0 else self.hw.eng_on

    def outputs(self, since=0):
        """[(pclk time, TSR offset, bit, crank degrees)] compare matches logged since index `since`"""
        h = self.hw
        return [(h.olog[i].t, h.olog[i].tsr, h.olog[i].bit, h.olog[i].deg) for i in range(since, h.olog_n)]

    def status(self):
        h = self.hw
        return 'rpm %.0f deg %.1f edges %s agck %d agckm %d' % (h.eng_rpm, h.eng_deg, list(h.eng_edges), h.agck, h.agckm)
