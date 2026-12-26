"""afterrun.py: 360101 key-off on the IROM build with the car's sensors and CS2: EEPROM pages written, after-run length.
    python afterrun.py <flash.bin> <eeprom.bin> <irom.bin> [seconds=920]
Result (tester 7555's files): pages 23-25 (fault memory) written within 1 s of key-off; the after-run counter
(0x383AF2, 0.1 s) runs to 8900 and the end flag FD90.7 sets at ~890 s (14.8 min): the ECU stays up that long."""
import sys, os
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, '..', 'fastcore'), H]
from emu_kline_fast import FastECU
fl, ee0, ir = [open(p, 'rb').read() for p in sys.argv[1:4]]; secs = int(sys.argv[4]) if len(sys.argv) > 4 else 920
ADC = {0: 0, 1: 155, 3: 868, 4: 480, 6: 306, 8: 147, 9: 74, 5: 664, 10: 566, 14: 537, 13: 920}
e = FastECU(fl, ee0, irom=ir, boot_ms=10)
for ch, raw in ADC.items(): e.L.cpu_set_adc(e.h, ch, raw)
e.run_until(10)
w16 = lambda a: e.e.cpu.extram[a - 0x380000] | e.e.cpu.extram[a - 0x380000 + 1] << 8
e.x.ext[0xFFC8] = e.x.ext[0xFFC8] & ~0x10            # terminal 15 off (P4.4)
t0 = e.now()
for k in range(1, secs + 1, 10):
    e.run_until(t0 + k)
    end = e.ir[0xFD90] >> 7 & 1
    print('+%4d s  after-run counter %5d  end flag %d  EEPROM pages changed %s' % (k, w16(0x383AF2), end, sorted({o // 16 for o in range(512) if e.x.spi.d[o] != ee0[o]})))
    if end: break
print('resets', e.srst())
