import sys,os,collections,pickle; sys.path.insert(0,r'D:\Foundation\emulators\me9')
import boot, engine, enginerun, me9hw
path,prog,out=sys.argv[1],sys.argv[2],sys.argv[3]
skip=[int(x,16) for x in sys.argv[4].split(',')] if len(sys.argv)>4 and sys.argv[4] else []
flash=open(path,'rb').read()
cpu,regs,b,hw=boot.build(path,core='c')
engine.Qadc(regs,enginerun.IDLE_VOLTS); engine.Mios(cpu,regs)
eng=engine.CrankModel(cpu,regs,hw,rpm=0)
cnt,pc,lr=cpu.flash_map(); cpu.flash_map_skip(skip)
cpu.run(me9hw.CPU_HZ)
immo=enginerun.find_immo(flash); eng.overrides.append(((cpu.r[13]+immo)&0xFFFFFFFF,1,6))
for rpm in (250,1200,800,800,2000,3000,4500,800,800):
    eng.set_rpm(rpm); cpu.run(me9hw.CPU_HZ)
import array
C=array.array('I',cnt); P=array.array('I',pc); L=array.array('I',lr)
pickle.dump((bytes(C),bytes(P),bytes(L)),open(out,'wb'))
h=collections.Counter(P[i] for i in range(0x200000) if C[i])
print('bulk', ','.join('%X'%k for k,v in h.items() if v>4096))
print('r2 %X r13 %X'%(cpu.r[2],cpu.r[13]))
print('resets',hw.reset_requests[:2],'bytes read',sum(1 for x in C if x))
