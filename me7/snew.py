"""Boot + crank test for any list of softwares from catalog.py."""
import sys, numpy as np, fastemu, catalog
from behave import kl15_pin
from collections import Counter
def snap(e): return np.frombuffer(bytes(e.cpu.extram[:0x10000])+bytes(e.cpu.iram[0xE000:0x10000]),dtype=np.uint16)
def idx2addr(i): b=2*i; return 0x300000+b if b<0x10000 else 0xE000+b-0x10000
def run(f, rpm):
    e=fastemu.make(f); e.set_ignore_srst(True); e.pin_in(*kl15_pin(f))
    for ch in range(16): e.adc(ch,{5:716,13:0xC0,1:0x60,3:0x3A0}.get(ch,0x200))
    e.run(20_000_000); boot=e.srst_log()[1]
    e.crank(250,cc=(15,),bits=(15,)); e.run(3_000_000); e.crank(rpm,cc=(15,),bits=(15,)); e.run(6_000_000)
    return e, boot
for sw in sys.argv[1:]:
    f=open(catalog.B(sw),'rb').read()
    if len(f)<0x100000: f=f+b'\xff'*(0x100000-len(f))
    try:
        e,boot=run(f,2000); a=snap(e); e2,_=run(f,3000); b=snap(e2)
        cand=[idx2addr(i) for i in np.where((abs(a.astype(int)-8000)<=8)&(abs(b.astype(int)-12000)<=12))[0]]
        internal=[c for c in cand if c<0x10000]
        rs=Counter('%02X'%r for _,r,_ in e.srst_reasons())
        print('%-7s clk %2.0f kl15 %s boot_rst %d total %d %s nmot %s'%(sw, e.clock_hz()/1e6, kl15_pin(f)[0], boot, e.srst_log()[1], dict(rs) if rs else '', ['%X'%c for c in (internal or cand)[:3]]), flush=True)
    except Exception as ex:
        print('%-7s ERROR %s'%(sw,ex), flush=True)
