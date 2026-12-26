"""22 scan of a Denso image for the naming tools: asks every DID the 1E10 or BH10 answered
(dids_si6.json / dids_v8.json) and writes dids_b1.json. Run from the scratch folder."""
import sys, json; sys.path.insert(0, 'D:/Foundation/emulators/denso/names')
from ecu import Ecu
src = json.load(open('dids_si6.json')); v8 = json.load(open('dids_v8.json'))
cand = sorted(set(src['dids']) | set(src.get('nrc', {})) | set(v8['dids']))
e = Ecu('b1'); e.run_ms(3000); e.drain(); e.ask([0x10, 0x03], phys=True)
out = {'dids': {}, 'nrc': {}}
for i, d in enumerate(cand):
    if i % 200 == 0: print(i, len(cand), flush=True)
    r = e.ask([0x22, int(d, 16) >> 8, int(d, 16) & 0xFF], phys=True, step=0.5)
    if r and r[0] == 0x62: out['dids'][d] = r[3:].hex()
    elif r: out['nrc'][d] = r.hex()
json.dump(out, open('dids_b1.json', 'w'))
print('answered', len(out['dids']), 'nrc', len(out['nrc']))
