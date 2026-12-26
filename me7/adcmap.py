import sys, csv
"""usage: python adcmap.py <flash.bin> <PID_RAM.csv>
Sweeps each on-chip ADC channel and prints which named RAM variables react."""
import fastemu
flash=open(sys.argv[1],'rb').read()
pids={}
for r in csv.DictReader(open(sys.argv[2])):
    try: a=int(r['Resolved Full Address'],16)
    except: continue
    pids.setdefault(a,[]).append((r['Name'], r['Access Type'], r['Description'][:40]))
def snap(e):
    return bytes(e.cpu.extram[:0x10000]), bytes(e.cpu.iram)
def val(s,a,t):
    ext,ir=s
    if a>=0x300000: m,o=ext,a-0x300000
    else: m,o=ir,a
    return m[o] if t!='word' else m[o]|(m[o+1]<<8)
def run(ch=None, raw=None, warm=20_000_000, after=6_000_000):
    e=fastemu.make(flash); e.set_ignore_srst(True)
    e.run(warm)
    if ch is not None: e.adc(ch, raw)
    e.run(after)
    return snap(e), e
ctl,_=run()
for ch in range(16):
    s,_=run(ch, 0x080)
    s2,_=run(ch, 0x380)
    hits=[]
    for a,lst in pids.items():
        for nm,t,d in lst:
            if t=='bit': continue
            v0,v1,v2=val(ctl,a,t),val(s,a,t),val(s2,a,t)
            if v1!=v0 or v2!=v0: hits.append('%s(%X:%d/%d/%d)'%(nm,a,v1,v0,v2))
    print('ch%2d:'%ch, len(hits), ' '.join(hits[:14]))
