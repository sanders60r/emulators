"""Functional test of Launch Control & Anti-Lag on 50GPHJ: force the driver inputs,
sweep rpm, and check the flags, ZWOUT and the cut words against the config."""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from patchcheck import *   # sets ME7_SPI=3
import fastemu, behave, catalog
CLUTCH, BRAKE, CCMAIN = (0xFD66, 3), (0xFD64, 12), (0xFD0A, 2)
WPED, TMOT, VFZG, RL = 0x301258, 0x30163A, 0x3015D8, 0xF473
ZWOUT, NMOT, FDE2, FDD0, CUT = 0xF33A, 0xF40E, 0xFDE2, 0xFDD0, 0x30249C

def force_byte(e, a, v):
    w = a & ~1; sh = 8 * (a & 1)
    e.cpu.L.cpu_force(e.cpu.h, w, 0xFFFF & ~(0xFF << sh), (v & 0xFF) << sh)

def boot(f, unlock=True):
    e = fastemu.make(f); e.set_ignore_srst(True); e.pin_in(*behave.kl15_pin(f))
    for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
    e.run(20_000_000); e.crank(250, cc=(15,), bits=(15,)); e.run(3_000_000)
    e.crank(900, cc=(15,), bits=(15,)); e.run(3_000_000)
    if unlock:
        # LA / MapSwitch start-up lock (17 Dec 2026): after every boot RA and the aggressive maps
        # stay off until the cruise main switch has been 1 once (unlock bits 0xFDDA .0/.1/.2).
        # Cruise ON here once; each scenario then forces its own switch state.
        e.force_bit(CCMAIN[0], CCMAIN[1], 1); e.run(1_500_000)
    return e

def sample(e, n=12, step=60_000):
    rows = []
    for _ in range(n):
        e.run(step)
        rows.append((e.cpu.phys_read8(NMOT) * 40, e.cpu.phys_read8(FDE2) & 1, e.cpu.phys_read8(FDD0) & 1,
                     e.cpu.phys_read8(ZWOUT), e.cpu.phys_read16(CUT), e.cpu.phys_read16(CUT + 2)))
    return rows

def summary(rows):
    fl = sum(r[1] for r in rows); ra = sum(r[2] for r in rows)
    zw = sorted({r[3] for r in rows}); cut = sum(1 for r in rows if r[4] == 0 and r[5] == 0)
    return 'nmot %4d  LC %2d/%d  RA %2d/%d  ZWOUT %s  cut %2d/%d' % (rows[-1][0], fl, len(rows), ra, len(rows), [hex(z) for z in zw][:4], cut, len(rows))

def scenario(f, name, rpm, clutch, wped, vfzg, tmot=0xC0, ccmain=0, brake=0, maf=0x150):
    e = boot(f)
    e.force_bit(CLUTCH[0], CLUTCH[1], clutch); e.force_bit(BRAKE[0], BRAKE[1], brake); e.force_bit(CCMAIN[0], CCMAIN[1], ccmain)
    force_byte(e, WPED, wped); force_byte(e, TMOT, tmot); force_byte(e, VFZG, vfzg)
    e.adc(0, maf); e.crank(rpm, cc=(15,), bits=(15,)); e.run(4_000_000)
    print('%-44s %s  resets %d' % (name, summary(sample(e)), len(e.srst_reasons())), flush=True)

if __name__ == '__main__':
    from patchcheck import patched
    path = sys.argv[1] if len(sys.argv) > 1 else None
    f = open(path, 'rb').read() if path else patched('LA', '50GPHJ'); path = path or 'LA on 50GPHJ'
    print(os.path.basename(path), ' cfg 0x17770..:', f[0x17770:0x17784].hex(' '))
    scenario(f, 'idle, nothing pressed', 900, 0, 0, 0)
    scenario(f, 'LC: clutch, stopped, pedal 100%, 4300 rpm', 4300, 1, 0xFF, 0)
    scenario(f, 'LC: same at 4700 rpm (above cut 4520)', 4700, 1, 0xFF, 0)
    scenario(f, 'LC: clutch, stopped, pedal 50%, 4300 rpm', 4300, 1, 0x80, 0)
    scenario(f, 'LC: cold engine (tmot raw 0x80)', 4300, 1, 0xFF, 0, tmot=0x80)
    scenario(f, 'flat-shift: clutch, moving 60, 5200 rpm', 5200, 1, 0xFF, 0x30)
    scenario(f, 'RA: cruise off, 3500 rpm, pedal 0, low load', 3500, 0, 0x00, 0x30, maf=0x0C0)
    scenario(f, 'RA: cruise ON (disarmed)', 3500, 0, 0x00, 0x30, ccmain=1, maf=0x0C0)
    scenario(f, 'RA: pedal 50% (not lift-off)', 3500, 0, 0x80, 0x30, maf=0x0C0)
