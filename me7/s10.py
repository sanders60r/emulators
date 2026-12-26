from paths import ARCHIVE, LIBRARY
import glob, re, numpy as np, fastemu
from behave import kl15_pin
from collections import Counter
S=ARCHIVE+'/Flash Bins/'
bins=sorted(set(glob.glob(S+'10-series/**/*.bin',recursive=True)+glob.glob(S+'Stock/10-series/**/*.bin',recursive=True)))
def snap(e): return np.frombuffer(bytes(e.cpu.extram[:0x10000])+bytes(e.cpu.iram[0xE000:0x10000]),dtype=np.uint16)
def run(f, rpm):
    e=fastemu.make(f); e.set_ignore_srst(True); e.pin_in(*kl15_pin(f))
    for ch in range(16): e.adc(ch,{5:716,13:0xC0,1:0x60,3:0x3A0}.get(ch,0x200))
    e.run(20_000_000); boot=e.srst_log()[1]
    e.crank(250,cc=(15,),bits=(15,)); e.run(3_000_000); e.crank(rpm,cc=(15,),bits=(15,)); e.run(6_000_000)
    return e, boot
def idx2addr(i): b=2*i; return 0x300000+b if b<0x10000 else 0xE000+b-0x10000
for p in bins:
    f=open(p,'rb').read()
    if len(f)<0x100000: f=f+b'\xff'*(0x100000-len(f))
    sw=p.split('10-series/')[1].split('/')[0]
    e,boot=run(f,2000); a=snap(e)
    ids=[m.group().decode() for m in re.finditer(rb'(?:7019[0-9A-Z ]{3,6}ME70[0-9]{11})|(?:[0-9A-Z]{2}[A-Z]{3,6}C)\b', bytes(e.cpu.extram[:0x10000]))][:2]
    e2,_=run(f,3000); b=snap(e2)
    cand=[idx2addr(i) for i in np.where((abs(a.astype(int)-8000)<=8)&(abs(b.astype(int)-12000)<=12))[0]]
    rs=Counter('%02X'%r for _,r,_ in e.srst_reasons())
    print('%-8s %-34s %4dK clk %2.0f kl15 %s boot_rst %d total %d reasons %s nmot? %s %s'%(sw, p.split('/')[-1][:34], len(open(p,'rb').read())//1024, e.clock_hz()/1e6, kl15_pin(f)[0]+'.%d'%(kl15_pin(f)[1].bit_length()-1), boot, e.srst_log()[1], dict(rs), ['%X'%c for c in cand[:3]], ids), flush=True)
