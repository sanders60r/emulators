from paths import ARCHIVE, LIBRARY
import re, sys, numpy as np, time
from behave import record, addr_to_idx, idx_to_addr
L=LIBRARY+'/'
U=ARCHIVE+'/Flash Bins/Stock/50-series/'
def xml_channels(p):
    s=open(p,encoding='utf-8',errors='ignore').read()
    out=[]
    for m in re.finditer(r'<ECUVariable>(.*?)</ECUVariable>', s, re.S):
        b=m.group(1); g=lambda k:(re.search('<%s>([^<]*)</%s>'%(k,k),b) or [None,None])[1]
        try: a=int(g('address'),16)
        except: continue
        out.append((g('name'), a, g('word')=='true'))
    return out
t=time.time()
A,_=record(open(U+'50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin','rb').read())
B,_=record(open(U+'50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin','rb').read())
print('recorded %d phases in %.0fs'%(A.shape[0], time.time()-t))
ta={n:(a,w) for n,a,w in xml_channels(L+'-2004 identifiers/50QKHJ/50QKHJ_Params.xml')}
tb={n:(a,w) for n,a,w in xml_channels(L+'-2004 identifiers/50QHHJ/50QHHJ_Params.xml')}
def vec(M, i, word):
    v=M[:,i].astype(np.int64)
    if word: v=v | (M[:,i+1].astype(np.int64)<<8)
    return v
# word vectors for all even offsets of B, byte vectors for all offsets
Bw=(B[:,0::2].astype(np.int64) | (B[:,1::2].astype(np.int64)<<8))
Bb=B.astype(np.int64)
ok=bad=amb=uninf=0
rows=[]
for n,(a,w) in ta.items():
    if n not in tb: continue
    i=addr_to_idx(a)
    if i is None: continue
    v=vec(A,i,w)
    if v.max()==v.min(): uninf+=1; continue
    M = Bw if w else Bb
    hits=np.where((M==v[:,None]).all(axis=0))[0]
    cand=[idx_to_addr(h*2 if w else h) for h in hits]
    truth=tb[n][0]
    if len(cand)==1:
        if cand[0]==truth: ok+=1
        else: bad+=1; rows.append(('WRONG',n,hex(a),hex(cand[0]),hex(truth)))
    elif len(cand)==0:
        rows.append(('none',n,hex(a),'',hex(truth)))
    else:
        amb+=1; rows.append(('ambig',n,hex(a),len(cand),hex(truth), truth in cand))
print('exact-trajectory matches: correct %d, wrong %d, ambiguous %d, constant (skipped) %d, of %d common channels'%(ok,bad,amb,uninf,len(set(ta)&set(tb))))
for r in rows: print(*r)
