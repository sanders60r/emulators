import sys
sys.path[:0] = ['/home/claude/vagemu/fastcore', '/home/claude/vagemu', '/home/claude/fastread']
from emu_kline_fast import FastECU
import ramhandler_orig as R
flash = open(sys.argv[1], 'rb').read()
blob = R.build(0x385000, R.TABLE_360101)[0]
for baud in (38400, 52800, 124800, 187500, 249600):
    e = FastECU(flash); k = e.client(log=lambda *a: None); k.connect(0x11, 'slow'); k.start_session(0x86, baud=baud); k.timing_fast()
    for i in range(0, len(blob), 0x40): k.write_memory(0x385000 + i, blob[i:i + 0x40])
    k.write_memory(0xE228, bytes.fromhex('0010e100'))
    t0 = e.now(); n = 0; ok = True
    for i in range(32):
        a = 0x800000 + i * 0xFD
        r = bytes(k.request(0xBC, bytes([a >> 16, (a >> 8) & 0xFF, a & 0xFF, 0xFD]))); n += len(r)
        ok &= r == flash[a - 0x800000:a - 0x800000 + 0xFD]
    dt = e.now() - t0
    print(f'{baud:6d}: 32 x 253 B read-any {"OK" if ok else "BAD"}: {dt/32*1000:.1f} ms per request, {n/dt/1024:.1f} KB/s -> 1 MB in {1048576/(n/dt)/60:.1f} min (ECU side only, no USB latency)', flush=True)
