import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recovertest as R
good = open(sys.argv[1], 'rb').read(); R.GOOD = good
hang = bytearray(good); hang[0x8200:0x8202] = b'\x0d\xff'
for name, img in (('hangs', bytes(hang)), ('erased', good[:0x8000] + b'\xff' * (len(good) - 0x8000)), ('healthy', good)):
    c, t, pc, _ = R.cold_catch(img, print)
    ok1 = t.start_pbl()
    e = c.e; end = e.states + 2.0 * e.clock_hz()      # 2 s with nothing on the bus (Antler closing and reopening the cable)
    while e.states < end: t.tick()
    pc2 = e.cpu.code_phys()
    t.fall_asleep(2.0); ok2 = t.start_pbl()
    print('%-8s catch C0 %s | after 2 s silence pc %05X | normal start C0 %s' % (name, 'C6' if ok1 else '-', pc2, 'C6' if ok2 else 'NO ANSWER'))
