"""O2Current_B1S1 on the 2 MB builds with the front A/F sensor active (17 Dec 2026).

    python o2live2a.py [a2 e3 t3]

The emulated ECU runs with the plant (ecu2a.Ecu(..., plant=True): afsensor.py, spiic.py), warm
coolant (AN18 = 560, 90 C) and the engine turning at 1500 rpm with prove2a.CAMS_2A. The heater
warms the element until the program sets its sensor-active flag; the plant then moves the
pump-current input until the program's lambda equals the plant lambda. The plant lambda (afsensor
MIX) is swept; at each point the OBD mode 01 PID 34 answer is compared with the RAM float the
handler reads: bytes C-D must equal trunc(mA * 256) + 0x8000, the encoding the 1E10 uses for
0xFFFF9AC0 (A/D sweep of its pump-current input, AN0, 7 points). Nothing is written to ECU RAM.

Closed loop itself is not reached: the program keeps all six cylinders in fuel cut (FFF90218 =
1.0, BCFC4..BD256) while FFF8C2CE is 0, a flag of the immobiliser's authentication block
(FFF8C2C4..FFF8C2CF, 0xF7340..). That is out of scope here and is not touched.
"""
import sys, struct
import ecu2a, prove2a

MIX = (1.0, 0.85, 1.15, 1.3, 0.92)


def run(w):
    b = prove2a.BUILD[w]; cur = prove2a.HINT[b]['O2Current_B1S1']
    e = ecu2a.Ecu(w, plant=True); B = e.car.board
    B.analog.update(prove2a.RUN_BOARD); B.analog[14] = int(14 / 20 * 4095); B.analog[18] = 560
    e.run_ms(3000)
    g = e.car.chip.bus.engine; g.wheel.set(60, 2, prove2a.CAMS_2A); g.rpm(1500); e.run_ms(10000)
    ok = 0
    for m in MIX:
        e.plant.MIX = m; e.run_ms(3000)
        r = e.ask(b'\x01\x34'); ma = struct.unpack('>f', e.ram(cur, 4))[0]
        cd = int.from_bytes(r[4:6], 'big'); want = int(ma * 256) + 0x8000
        ok += cd == want
        print('%s lambda %.2f  %08X = %+.4f mA  PID 34 C-D %04X  expected %04X  %s'
              % (b, m, cur, ma, cd, want, 'ok' if cd == want else 'DIFFERENT'), flush=True)
    return ok == len(MIX)


if __name__ == '__main__':
    res = {w: run(w) for w in (sys.argv[1:] or ['a2', 'e3', 't3'])}
    print(res)
    sys.exit(0 if all(res.values()) else 1)
