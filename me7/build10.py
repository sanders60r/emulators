from collections import Counter
import re, sys
from build_xml import build
from score10 import B, X, N
T=lambda k:(B[k], X[k]+'_Params.xml', X[k]+'_PID_RAM.csv')
jobs={'EN':['ER','EV'],'EP':['ER','EV'],'EQ':['ER','EV'],'L0':['J0','R1'],'N0':['J0','R1'],'MQ':['MM']}
for k in sys.argv[1:] or jobs:
    name=N[k]
    rows=build(B[k], X[k]+'_PID_RAM.csv', [T(t) for t in jobs[k]], 'out/%s_Params.xml'%name, 'out/%s_Params_build_report.csv'%name, name)
    c=Counter(r[2] for r in rows)
    s=open('out/%s_Params.xml'%name).read()
    d={m.group(2):m.group(1) for m in re.finditer(r'<address>(0x[0-9A-F]+)</address>.*?<name>([^<]+)</name>',s,re.S)}
    print(name, dict(c), {kk:d.get(kk) for kk in ('nmot_w','rl_w','ub','te_w','tevfakge_w','zwout')}, flush=True)
    for r in rows:
        if 'disagree' in r[2] or 'PID over' in r[2]: print('    ',r[:3], r[3][:100])
