import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recovertest as R
from tester import Tester
from flashtest import flash as _f, blocks, SBL_DEFAULT
good = open(sys.argv[1], 'rb').read(); R.GOOD = good
hang = bytearray(good); hang[0x8200:0x8202] = b'\x0d\xff'
c, t, pc, _ = R.cold_catch(bytes(hang), print)
print('caught: pc %05X' % pc)
print('probe C0 ->', 'C6' if t.start_pbl() else 'none')
t.fall_asleep(2.0)                     # what Antler's normal flash does first
print('pc after 2 s more FF 86: %05X' % c.e.cpu.code_phys())
print('second C0 ->', 'C6' if t.start_pbl() else 'none')
sbl = open(SBL_DEFAULT, 'rb').read()
print('load SBL:', t.load_sbl(sbl, 0x31C000) or 'OK', '| start SBL:', t.start_sbl(0x31C000) or 'OK')
