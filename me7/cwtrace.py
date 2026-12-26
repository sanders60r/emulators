import sys,ctypes,collections,json,fastemu,behave
L=fastemu._load()
L.cpu_watch.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32]; L.cpu_watch_n.argtypes=[ctypes.c_void_p]; L.cpu_watch_n.restype=ctypes.c_uint32
L.cpu_watch_get.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int]; L.cpu_watch_get.restype=ctypes.c_uint32
def trace(path,lo,hi,insn=60_000_000):
    flash=open(path,'rb').read()
    e=fastemu.make(flash); e.set_ignore_srst(True)
    e.pin_in(*behave.kl15_pin(flash))
    for ch in range(16): e.adc(ch, behave.BASE.get(ch,0x200))
    L.cpu_watch(e.cpu.h,lo,hi)
    e.run(20_000_000)
    e.crank(250,cc=(15,),bits=(15,)); e.run(3_000_000)
    e.crank(900,cc=(15,),bits=(15,)); e.run(insn)
    n=L.cpu_watch_n(e.cpu.h); rd=collections.defaultdict(collections.Counter)
    for i in range(n): rd[L.cpu_watch_get(e.cpu.h,i,0)][L.cpu_watch_get(e.cpu.h,i,1)]+=1
    return rd,n
if __name__=='__main__':
    p,lo,hi=sys.argv[1],int(sys.argv[2],16),int(sys.argv[3],16)
    rd,n=trace(p,lo,hi)
    print('reads',n)
    for a in sorted(rd): print('%05X'%a, ' '.join('%05X:%d'%(pc,c) for pc,c in rd[a].most_common(6)))
