from paths import ARCHIVE, LIBRARY
import re, time
from behave import record
from matcher import match
from match_test_common import xml_channels
L=LIBRARY+'/'
U=ARCHIVE+'/Flash Bins/Stock/50-series/'
A,_=record(open(U+'50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin','rb').read())
B,_=record(open(U+'50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin','rb').read())
ta=xml_channels(L+'-2004 identifiers/50QKHJ/50QKHJ_Params.xml')
tb={n:a for n,a,w in xml_channels(L+'-2004 identifiers/50QHHJ/50QHHJ_Params.xml')}
res=match(A,B,[c for c in ta if c[0] in tb])
from collections import Counter
cnt=Counter()
for n,a,w in ta:
    if n not in tb or n not in res: continue
    addr,sc,note=res[n]
    if note=='constant': cnt['constant']+=1; continue
    ok = addr==tb[n]
    cnt[(note, ok)]+=1
    if note.startswith('aligned') and not ok: print('!!', n)
    if not ok: print('MISS %-12s tmpl %06X got %s truth %06X score %.3f %s'%(n,a,('%06X'%addr) if addr else '-',tb[n],sc,note))
print(cnt)
