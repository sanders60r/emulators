exec(open('t4.py').read().split('for nm, path')[0])
import random
ramp = list(range(900, 6401, 100)); ramp = ramp + ramp[::-1]
def soak(path, live, write):
    random.seed(7); _, e = boot(path)
    if live: load(e, stock); e.cpu.phys_write16(FLAG, 0xA55A)
    c0 = 4 + 2 * nx + 2 * ny; w = 0
    for rep in range(3):
        for i, rpm in enumerate(ramp):
            m = 0x0C0 + int((0x330 - 0x0C0) * (0.5 + 0.5 * __import__('math').sin(i / 9)))
            e.crank(rpm, cc=(15,), bits=(15,)); e.adc(0, m); e.adc(1, m - 0x60); e.adc(3, 0x3FF - m + 0x60)
            for _ in range(10):
                if write:
                    k = random.randrange(256)
                    e.cpu.phys_write16(RAMTAB + c0 + 2 * k, int(struct.unpack_from('<H', stock, c0 + 2 * k)[0] * random.uniform(0.85, 1.15))); w += 1
                e.run(50_000)
    return (e.cpu.icount - 23_000_000) // 10**6, w, [r[1] for r in e.srst_reasons()]
print('stock bin      ', soak(STOCK, False, False))
print('live, no edits ', soak(LIVE, True, False))
print('live, edits    ', soak(LIVE, True, True))
