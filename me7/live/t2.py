from model import *
import pickle
res = {}
for name, path, live in (('stock', STOCK, False), ('shim_off', LIVE, False), ('shim_on', LIVE, True)):
    f, e = boot(path); blk = f[TAB:TAB + 580]
    if live:
        for k in range(0, 580, 2): e.cpu.phys_write16(RAMTAB + k, struct.unpack_from('<H', blk, k)[0])
        e.cpu.phys_write16(FLAG, 0xA55A)
    log = sweep2(e, PTS)
    err = [abs(interp(blk, x, y) - r) for x, y, p, r, _ in log]
    print(name, 'calls', len(log), 'resets', e.srst_reasons(), 'ptrs', {hex(p) for *_, p, r, i in [(a, b, c, d, i) for a, b, c, d, i in log]},
          'max|model-ecu|', max(err), 'distinct (x,y)', len({(x, y) for x, y, *_ in log}))
    res[name] = log
pickle.dump(res, open('/tmp/t2.pkl', 'wb'))
