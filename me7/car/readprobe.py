"""readprobe.py: which memory the running 50GPHJ application and Antler's secondary bootloader will read (1 Dec 2026).
    python car/readprobe.py <flash.bin> [--sbl car/p2_me7_sbl.bin]
1. Application, D2 0xBB (ReadDataByAddress) and 0xA7 (ReadDataByOffset) at addresses in every space.
   Result on 50GPHJ: 0xBB answers only 0x300000-0x31FFFF (7F BB 31 elsewhere). 0xA7 reads through the data pages:
   0xC000-0xFFFF straight (SFR, ESFR, IRAM, XRAM, CAN), 0x0000-0x7FFF -> flash 0x10000-0x17FFF (DPP0/1),
   0x30/31xxxx -> RAM; 0x000000 refused (7F A7 12). So SYSCON (0xFF12) can be read on a running car.
2. Bootloader: fall asleep, PBL, Antler's SBL, then BC <addr32>: answers 6 bytes from any address (segment 0, XRAM,
   IRAM, SFRs, RAM, flash). Registers there are the bootloader's, RAM is as at the reset.
Read only: nothing is erased or written."""
import sys, os, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from tester import Tester
ECM = 0x7A
ap = argparse.ArgumentParser(); ap.add_argument('bin'); ap.add_argument('--sbl', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'p2_me7_sbl.bin'))
a = ap.parse_args()
f = open(a.bin, 'rb').read()
c = Car(f); e = c.e; e.flash_commands(True); c.run(40_000_000)
t = Tester(c, log=lambda *x: None)
def collect(sec=0.06):
    out = []; t0 = e.states
    while e.states - t0 < sec * e.clock_hz():
        t.tick(); out += [bytes(d) for _, i, d in t.answers() if i in (0x01200021, 0x00000021)]
    return out
def d2(payload): t.answers(); t.send([0xC8 + len(payload)] + payload); return collect()
def mem(x, n=4): return bytes(e.cpu.phys_read8(x + k) for k in range(n)).hex(' ')
ADDRS = [0x300000, 0x303EFE, 0x310000, 0x000000, 0x000100, 0x008000, 0x00C000, 0x00D99C, 0x00E000, 0x00EF00,
         0x00F000, 0x00F600, 0x00F8AC, 0x00FE00, 0x00FF12, 0x010000, 0x07F000]
for name, mk in (('0xBB', lambda x: [ECM, 0xBB, x >> 16 & 0xFF, x >> 8 & 0xFF, x & 0xFF, 4]),
                 ('0xA7', lambda x: [ECM, 0xA7, x >> 16 & 0xFF, x >> 8 & 0xFF, x & 0xFF, 1, 4])):
    print('application, D2', name)
    for x in ADDRS:
        r = d2(mk(x)); print('  %06X -> %-44s memory %s' % (x, ' | '.join(y.hex(' ') for y in r[:2]) or 'no answer', mem(x)))
sbl = open(a.sbl, 'rb').read()
t.fall_asleep(); ok = t.start_pbl() is not None
print('bootloader: PBL', ok, 'load SBL', t.load_sbl(sbl, 0x31C000) or 'OK', 'start', t.start_sbl(0x31C000) or 'OK')
for x in [0x000000, 0x000100, 0x008000, 0x00E000, 0x00F600, 0x00FE00, 0x00FF12, 0x00F000, 0x300000, 0x3033BC, 0x310000, 0x0FFFF0]:
    t.answers(); t.send([ECM, 0xBC, x >> 24 & 0xFF, x >> 16 & 0xFF, x >> 8 & 0xFF, x & 0xFF]); r = collect(0.05)
    print('  BC %06X -> %-26s memory %s' % (x, ' / '.join(y.hex(' ') for y in r[:2]) or 'no answer', mem(x, 6)))
