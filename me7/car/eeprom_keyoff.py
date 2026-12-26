"""eeprom_keyoff.py: key-off with a real EEPROM (rebuilt from a car RAM dump by eemap.py): which pages the after-run writes.
    python car/eeprom_keyoff.py <flash.bin> <car_RAM.bin> [seconds]
Result on 50GPHJ (alexS0r / Feb 2nd 2025 dumps): the firmware accepts all 29 mirrored pages (no writes while on);
key-off writes pages 2-9 (fault memory) within 0.05-0.18 s; checksum pages are only written if they changed."""
import sys, os
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]
import fastemu, eemap, behave
f = open(sys.argv[1], 'rb').read(); ram = open(sys.argv[2], 'rb').read(); secs = float(sys.argv[3]) if len(sys.argv) > 3 else 30
img = eemap.image_from_dump(f, ram)
e = fastemu.make(f, img); e.set_ignore_srst(True); pin = behave.kl15_pin(f); e.pin_in(*pin)
for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
F = e.clock_hz(); ev = []; cur = []; ox, osel = e.eeprom.xfer, e.eeprom.select
ab = e.ee_addr_bytes
def xf(b): cur.append(b); return ox(b)
def sel(on):
    if not on and cur and cur[0] & 0xF7 in (2, 3):
        a = (cur[1] << 8 | cur[2]) if ab == 2 else ((cur[0] >> 3 & 1) << 8 | cur[1])
        ev.append((e.states / F, 'W' if cur[0] & 0xF7 == 2 else 'R', a))
    if not on: cur.clear()
    return osel(on)
e.eeprom.xfer, e.eeprom.select = xf, sel
e.run(int(F / 6 * 6))
print('key on 6 s: resets %d, EEPROM reads %d, writes %d' % (e.srst_log()[1], sum(x[1] == 'R' for x in ev), sum(x[1] == 'W' for x in ev)))
t0 = e.states / F; n0 = len(ev); before = bytes(e.eeprom.mem)
port, mask = pin; e.pin_in(port, e.pin_in(port) & ~mask)
e.run(int(F / 6 * secs))
for x in ev[n0:]:
    if x[1] == 'W': print('  +%.2f s write page %d' % (x[0] - t0, x[2] // 16))
print('pages changed:', sorted({o // 16 for o in range(len(before)) if before[o] != e.eeprom.mem[o]}))
