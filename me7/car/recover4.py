"""Antler's planned catch loop: from before key-on, FF 86 every 5 ms and C0 every 250 ms
until a C6 comes back; then 2 s of silence; then the normal start (2 s FF 86 + C0)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recovertest as R
from carsim import Car
from tester import Tester
good = open(sys.argv[1], 'rb').read(); R.GOOD = good
hang = bytearray(good); hang[0x8200:0x8202] = b'\x0d\xff'
R._addrs.for_flash = lambda f, log=None: R._for_flash(good)
import carsim as _cs; _cs.addrs.for_flash = R._addrs.for_flash
for name, img in (('hangs', bytes(hang)), ('erased', good[:0x8000] + b'\xff' * (len(good) - 0x8000)), ('healthy', good)):
    c = Car(img); e = c.e; e.flash_commands(True); t = Tester(c, log=lambda *a: None)
    hz = e.clock_hz(); nxt = 0; nc0 = 0.25 * hz; caught = None; seen = len(t.answers())
    while e.states < 5 * hz and caught is None:
        if e.states >= nxt: t.send([0xFF, 0x86]); nxt += 5e-3 * hz
        if e.states >= nc0: t.send([0x7A, 0xC0]); nc0 += 0.25 * hz
        t.tick()
        a = t.answers()
        if any(len(d) >= 2 and d[1] == 0xC6 for (_, _, d) in a[seen:]): caught = e.states / hz
        seen = len(a)
    end = e.states + 2.0 * hz
    while e.states < end: t.tick()
    t.fall_asleep(2.0); ok = t.start_pbl()
    print('%-8s C6 at %s | normal start: %s' % (name, ('%.2f s' % caught) if caught else 'never', 'C6' if ok else 'NO ANSWER'))
