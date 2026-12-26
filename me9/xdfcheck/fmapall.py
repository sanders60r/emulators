import sys,subprocess,os
sys.path.insert(0,r'D:\Foundation\emulators\me9'); import enginerun
from multiprocessing.pool import ThreadPool
def one(pp):
    prog,path=pp; skip=''; log=[]
    for i in range(4):
        o=subprocess.run([sys.executable,'fmap.py',path,prog,'fmap_%s.pkl'%prog,skip],capture_output=True,text=True).stdout
        log.append(o)
        nb=[l.split(' ',1)[1].strip() for l in o.splitlines() if l.startswith('bulk')]
        if not nb or not nb[0]: break
        skip=','.join(x for x in (skip,nb[0]) if x)
    return prog,skip,log[-1]
progs=[(p,path) for p,path in enginerun.programs()]
for r in ThreadPool(8).map(one,progs): print(r[0],'skip',r[1],r[2].replace('\n',' | '))
