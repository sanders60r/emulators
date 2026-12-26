"""MapSwitch functional test (50GPHJ): raise the aggressive KFZW copy by +8 raw (+6 deg)
and check ignition follows the cruise main switch (ON = stock set, OFF = aggressive)."""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from la_func import boot, force_byte, ZWOUT, NMOT
import fastemu
from patchcheck import patched
src = patched('MS', '50GPHJ')
agg = bytearray(src)
for a in range(0xD400, 0xD4C0): agg[a] = min(0xFF, agg[a] + 8)
assert agg[0xD400:0xD4C0] != src[0xD400:0xD4C0]
ZWBAS = None
def run(f, cc, rpm, maf):
    e = boot(bytes(f)); e.force_bit(0xFD0A, 2, cc)
    e.adc(0, maf); e.crank(rpm, cc=(15,), bits=(15,)); e.run(6_000_000)
    z = []
    for _ in range(20): e.run(50_000); z.append(e.cpu.phys_read8(ZWOUT))
    return sum(z) / len(z), len(e.srst_reasons())
for rpm, maf in ((1500, 0x100), (2500, 0x180), (3500, 0x220), (4500, 0x2A0)):
    r = [run(f, cc, rpm, maf) for f, cc in ((src, 1), (src, 0), (agg, 1), (agg, 0))]
    print('%4d rpm  ZWOUT raw  stock-maps cruise ON %.1f / OFF %.1f   | aggressive+8: ON %.1f / OFF %.1f   resets %s' % (rpm, *[x[0] for x in r], [x[1] for x in r]), flush=True)
