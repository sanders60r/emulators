"""Emulator check of sensorless flex v7.2's EEPROM copy (battery-disconnect persistence) on one build.

    python car/flex_ee_test.py <stock bin> [profile id] [patched bin]

With a patched bin (a file made by the patcher, e.g. TESTNOFLEXSET_SFlex7-fuel.bin) that file is tested as it is;
the stock bin is then its original, used for the 'stock' step.

EEPROM at the start: pages 14-31 as on every car read (zeros + checksum), the rest FF.
  first     first start with nothing stored: fallback (source 2) = the file's first-start factor (base fuel), no resets
  save      learned values put in retained RAM: page 31 in the RAM mirror holds them, checksum right
  keyoff    key off: the stock after-run writes page 31 to the EEPROM
  battery   new ECU (RAM cleared) with that EEPROM: source 3, the values back, settled taken, no resets
  keycyc    normal key cycle (retained RAM kept) after it: source 1 (retained RAM still comes first)
  corrupt   page 31 with a bad checksum: not taken, fallback (source 2) = the base fuel, x1.000
  reflash   a new flash (other settings) with the EEPROM as it is: the learned value comes back (source 3)
  stock     the stock bin boots with page 31 filled: no resets (patch removed, data left in the EEPROM)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fastemu, behave
from carsim import Car
from engine import Engine
import me7_flex_v7_build as B

path = sys.argv[1]
pump = open(path, 'rb').read()
ids = B.identify(pump); assert ids, 'not recognised'
pid = sys.argv[2] if len(sys.argv) > 2 else ids[0]; P = B.PROFILES[pid]; B.configure(P)
if len(sys.argv) > 3:                                         # a ready-made file, tested as it is
    flash = open(sys.argv[3], 'rb').read()
    assert flash[B.FUEL_HOOK:B.FUEL_HOOK + 4] == B.HOOKS[0][2], 'flex is not installed in ' + sys.argv[3]
    assert B.unpatch(flash)[0] == pump, 'the stock bin given is not this file\'s original'
else:
    flash, info = B.patch(pump, profile=pid)
W = P['WORK']; PG = P['EE_PAGE']; Q = P.get('VARIANT') == 'Q'
FB = flash[B.CFG + 6] | flash[B.CFG + 7] << 8   # first-start factor in the file (base fuel = 0x8000)
R = lambda e, a: e.cpu.phys_read16(a)
fails = 0
def check(name, ok, msg):
    global fails
    fails += not ok
    print('  %-8s %s  %s' % (name, 'PASS' if ok else 'FAIL', msg), flush=True)

def ck(b, p): return (0xFFFF - ((sum(b[:14]) + p - 1) & 0xFFFF)) & 0xFFFF
n = fastemu._ee_probe(flash); img0 = bytearray(b'\xff' * (1024 if n == 2 else 512))
for p in range(14, 32):
    pg = bytearray(16); c = ck(pg, p); pg[14:16] = bytes([c & 0xFF, c >> 8]); img0[p * 16:p * 16 + 16] = pg

_make = fastemu.make
def car(fl, image):
    fastemu.make = lambda f, eeprom=None, **k: _make(f, bytes(image), **k)
    try: c = Car(fl)
    finally: fastemu.make = _make
    return c, Engine(c)

def page(e): return bytes(e.cpu.phys_read8(PG + i) for i in range(16))

# ---- first start, then a learned state
c, eng = car(flash, img0); e = c.e
c.start(900, hook=eng); c.run(40_000_000, hook=eng)
check('first', R(e, W + 8) == 2 and abs(R(e, 0x303E90) - FB) < 100 and not e.srst_reasons(),
      'source %d (2 = fallback), ff %.4f (file %.4f), resets %d, fuel calls %d' % (R(e, W + 8), R(e, 0x303E90) / 32768, FB / 32768, len(e.srst_reasons()), R(e, W + 6)))
ff = int(1.2 * 32768); wlo, whi, cap, lvl = 32768, int(1.4 * 32768), 64, 345
vals = [(0x303E90, ff), (0x303E92, ff ^ 0xFFFF), (0x303E94, wlo), (0x303E96, whi), (0x303E98, cap), (0x303E9A, 0xA5)]
if Q: vals.append((0x303E9C, lvl))
for a, x in vals: e.cpu.phys_write16(a, x)
c.run(20_000_000, hook=eng)
pgb = page(e)
want = [0x4653, ff, wlo, whi, cap, 0xA5, lvl if Q else 0]
got = [pgb[2 * k] | pgb[2 * k + 1] << 8 for k in range(8)]
check('save', got[:7] == want and got[7] == ck(pgb, 31), 'page 31 in the mirror at 0x%06X: %s' % (PG, pgb.hex(' ')))
# ---- key off: the stock after-run writes the page
port, mask = behave.kl15_pin(flash); e.pin_in(port, e.pin_in(port) & ~mask)
e.run(int(e.clock_hz() * 8))                     # the page goes out within ~1 s of key-off
eep = bytes(e.eeprom.mem)
check('keyoff', eep[31 * 16:32 * 16] == pgb, 'EEPROM page 31 after key-off: %s' % eep[31 * 16:32 * 16].hex(' '))
# ---- battery disconnect: new ECU, RAM cleared, the EEPROM as it is now
c2, eng2 = car(flash, eep); e2 = c2.e
c2.start(900, hook=eng2); c2.run(40_000_000, hook=eng2)
back = [R(e2, a) for a, _ in vals]
check('battery', R(e2, W + 8) == 3 and R(e2, 0x303E90) == ff and R(e2, W + 0x10) == 1 and R(e2, 0x303E98) == cap
      and (not Q or R(e2, 0x303E9C) == lvl) and not e2.srst_reasons(),
      'source %d (3 = EEPROM copy), ff %.4f, settled this start %d, cap %d%s, resets %d' %
      (R(e2, W + 8), R(e2, 0x303E90) / 32768, R(e2, W + 0x10), R(e2, 0x303E98),
       ', saved level %d' % R(e2, 0x303E9C) if Q else '', len(e2.srst_reasons())))
# ---- normal key cycle after it: retained RAM kept
keep = [(lo, bytes(e2.cpu.phys_read8(a) for a in range(lo, hi))) for lo, hi in (((0x303000 if Q else 0x303180), 0x303F00), (0x309FFE, 0x310000))]
c3, eng3 = car(flash, bytes(e2.eeprom.mem)); e3 = c3.e
for lo, data in keep:
    for i, x in enumerate(data): e3.cpu.phys_write8(lo + i, x)
c3.start(900, hook=eng3); c3.run(40_000_000, hook=eng3)
check('keycyc', R(e3, W + 8) == 1 and abs(R(e3, 0x303E90) - ff) < 200 and not e3.srst_reasons(),
      'source %d (1 = retained RAM), ff %.4f' % (R(e3, W + 8), R(e3, 0x303E90) / 32768))
# ---- corrupt page: not taken
bad = bytearray(eep); bad[31 * 16 + 3] ^= 0x10
c4, eng4 = car(flash, bad); e4 = c4.e
c4.start(900, hook=eng4); c4.run(40_000_000, hook=eng4)
check('corrupt', R(e4, W + 8) == 2 and abs(R(e4, 0x303E90) - FB) < 100 and not e4.srst_reasons(), 'source %d (2 = fallback), ff %.4f, resets %d' % (R(e4, W + 8), R(e4, 0x303E90) / 32768, len(e4.srst_reasons())))
# ---- a re-flash (another response setting) with the EEPROM as it is: the learned value comes back
re, _ = B.patch(pump, profile=pid, gain=250, gain_slow=16, steady=38)
c6, eng6 = car(re, eep); e6 = c6.e
c6.start(900, hook=eng6); c6.run(40_000_000, hook=eng6)
check('reflash', R(e6, W + 8) == 3 and R(e6, 0x303E90) == ff and not e6.srst_reasons(),
      'new flash, same EEPROM: source %d (3 = EEPROM copy), ff %.4f, resets %d' % (R(e6, W + 8), R(e6, 0x303E90) / 32768, len(e6.srst_reasons())))
# ---- stock bin with the page left in the EEPROM
c5, eng5 = car(pump, eep); e5 = c5.e
c5.start(900, hook=eng5); c5.run(40_000_000, hook=eng5)
check('stock', not e5.srst_reasons() and page(e5) == pgb, 'resets %d, page 31 loaded and left alone' % len(e5.srst_reasons()))
print('%s %s: %s' % (pid, os.path.basename(path), 'ALL PASS' if not fails else '%d FAIL' % fails), flush=True)
