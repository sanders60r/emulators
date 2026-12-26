"""Boot an ME7 flash image in the emulator and write a RAM dump.

usage: python gen_dump.py <flash.bin> <out_RAM.bin> [instructions=12000000]

Writes 0x300000-0x30FFFF (64 KB, same layout as a real ECU RAM read via
D2 0xBB) and, next to it, <out>.iram.bin with on-chip RAM 0x00E000-0x00FFFF.
Software resets are logged, not fatal. Prints the ident strings found.
"""
import sys, re, time
import fastemu

flash = open(sys.argv[1], 'rb').read()
out = sys.argv[2]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 20_000_000
e = fastemu.make(flash)
e.set_ignore_srst(True)
t = time.time()
e.run(n)
ram = bytes(e.cpu.extram[:0x10000])
open(out, 'wb').write(ram)
open(out.rsplit('.', 1)[0] + '.iram.bin', 'wb').write(bytes(e.cpu.iram[0xE000:]))
print("%s: %d instructions, %.2f s simulated, %.0f s real, software resets: %d" % (
    sys.argv[1], e.cpu.icount, e.states / 40e6, time.time() - t, e.srst_log()[1]))
for m in re.finditer(rb'[0-9A-Z]{6,}[ -~]*', ram):
    if len(m.group()) >= 8:
        print("  0x%06X  %s" % (0x300000 + m.start(), m.group().decode()))
