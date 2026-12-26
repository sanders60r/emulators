"""didall.py for the 2 MB builds (ecu2a): every 22 DID 0000-FFFF in the extended session; positive
answers -> dids_<w>.json. Run from the scratch folder: python didall2a.py a2|e3|t3"""
import sys, json, time; from ecu2a import Ecu
w = sys.argv[1]
e = Ecu(w); e.run_ms(2000); e.drain()
print('10 03 ->', (e.ask([0x10, 0x03], phys=True) or b'').hex(), flush=True)
out = {}; t0 = time.time(); nrc = {}
for d in range(0x10000):
    if d % 0x400 == 0:
        a = e.ask([0x3E, 0x00], phys=True)
        if not a or a[0] != 0x7E: e.ask([0x10, 0x03], phys=True)
        print('%04X %d found %.0fs' % (d, len(out), time.time() - t0), flush=True)
    a = e.ask([0x22, d >> 8, d & 0xFF], phys=True, step=0.5)
    if a is None: continue
    if a[0] == 0x62: out['%04X' % d] = a[3:].hex()
    else: nrc[a[2]] = nrc.get(a[2], 0) + 1
json.dump({'dids': out, 'nrc': {'%02X' % k: v for k, v in nrc.items()}}, open('dids_%s.json' % w, 'w'), indent=0)
print('done', len(out), nrc)
