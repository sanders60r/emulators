from paths import ARCHIVE, LIBRARY
from behave import record
from matcher import match
from match_test_common import xml_channels
import pidport
from collections import Counter
L=LIBRARY+'/'
U=ARCHIVE+'/Flash Bins/Stock/50-series/'
A,_=record(open(U+'50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin','rb').read())
B,_=record(open(U+'50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin','rb').read())
ta=xml_channels(L+'-2004 identifiers/50QKHJ/50QKHJ_Params.xml')
tb={n:a for n,a,w in xml_channels(L+'-2004 identifiers/50QHHJ/50QHHJ_Params.xml')}
P1=pidport.load(L+'-2004 identifiers/50QKHJ/50QKHJ_PID_RAM.csv')
import os
qh_pid=L+'-2004 identifiers/50QHHJ/50QHHJ_PID_RAM.csv'
P2=pidport.load(qh_pid)
res=match(A,B,[c for c in ta if c[0] in tb])
c=Counter()
for n,a,w in ta:
    if n not in tb: continue
    beh=res.get(n,(None,0,'-'))
    pid,_=pidport.port(a,P1,P2)
    b_ok = beh[0]==tb[n] if beh[0] else None
    p_ok = pid==tb[n] if pid else None
    c[('beh', b_ok)]+=1; c[('pid', p_ok)]+=1
    final = beh[0] if beh[0] and beh[2]!='constant' else pid
    c[('combined', final==tb[n] if final else None)]+=1
    if final and final!=tb[n]: print('MISS',n,hex(a),hex(final),hex(tb[n]),beh[2], 'pid', hex(pid) if pid else '-')
    if beh[0] and pid and beh[0]!=pid: print('DISAGREE',n,hex(beh[0]),hex(pid),'truth',hex(tb[n]))
for k in sorted(c, key=str): print(k, c[k])
print('--- PID first, behaviour second ---')
c2=Counter(); unres=[]; behonly=[]; confirmed=0
for n,a,w in ta:
    if n not in tb: continue
    beh=res.get(n,(None,0,'-')); pid,_=pidport.port(a,P1,P2)
    b=beh[0] if beh[0] and beh[2]!='constant' else None
    final = pid or b
    if pid and b and pid==b: confirmed+=1
    if not pid and b: behonly.append(n)
    if not final: unres.append(n)
    c2[final==tb[n] if final else None]+=1
print(c2, 'confirmed by both:', confirmed)
print('behaviour-only (no PID identifier):', behonly)
print('unresolved:', unres)
