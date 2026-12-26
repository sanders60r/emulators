import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from la_func import *
from patchcheck import patched
f = patched('LA', '50GPHJ')
for brake in (0, 1):
    e = boot(f)
    e.force_bit(*CLUTCH, 1); e.force_bit(*BRAKE, brake); force_byte(e, WPED, 0xFF); force_byte(e, TMOT, 0xC0); force_byte(e, VFZG, 0x30)
    e.adc(0, 0x150); e.crank(5200, cc=(15,), bits=(15,))
    out = []
    for k in range(40):
        e.run(1_000_000)
        out.append('%d%s' % (e.cpu.phys_read8(FDE2) & 1, 'c' if e.cpu.phys_read16(CUT) == 0 else '.'))
    print('brake', brake, 'flat-shift flag/cut per 1M insns:', ' '.join(out), ' counter', e.cpu.phys_read16(0x301810))
