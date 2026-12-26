import sys, hashlib
import emu as EM, fastemu
from multi_bins import bins
name=sys.argv[1]; total=int(sys.argv[2]); step=int(sys.argv[3])
f=open(bins[name],'rb').read()
a=EM.make(f); a.cpu.ignore_srst=True; a.cpu.srst_log=[]
b=fastemu.make(f); b.set_ignore_srst(True)
done=0; bad=False
while done<total:
    a.run(step); b.run(step); done+=step
    ia, ib = bytes(a.cpu.iram), bytes(b.cpu.iram)
    ea, eb = bytes(a.cpu.extram), bytes(b.cpu.extram)
    if ia!=ib or ea!=eb or a.cpu.code_phys()!=b.cpu.code_phys():
        d=[hex(i) for i in range(0x10000) if ia[i]!=ib[i]][:8]
        de=[hex(0x300000+i) for i in range(0x20000) if ea[i]!=eb[i]][:8]
        print(name,'DIVERGE at <=',done,'pc %06X/%06X'%(a.cpu.code_phys(),b.cpu.code_phys()),'iram',d,'ext',de); bad=True; break
if not bad: print(name,'identical for',done,'instructions; ram md5',hashlib.md5(ea).hexdigest()[:12])
