from collections import Counter
import re, sys
from build_xml import build
from score20 import B, X
T=lambda k:(B[k], X[k]+'_Params.xml', X[k]+'_PID_RAM.csv')
jobs={'20KSHJ':(B['KS'], X['KS']+'_PID_RAM.csv', [T('KT'),T('KP')]),
      '20FQMA':(B['FQ'], X['FQ']+'_PID_RAM.csv', [T('FW')])}
for name in sys.argv[1:] or jobs:
    tb,tp,tt=jobs[name]
    rows=build(tb,tp,tt,'out/%s_Params.xml'%name,'out/%s_Params_build_report.csv'%name,name)
    print(name, dict(Counter(r[2] for r in rows)))
    for r in rows:
        if r[2]!='kept': print('   ',r[:3], r[3][:90])
    s=open('out/%s_Params.xml'%name).read()
    d={m.group(2):m.group(1) for m in re.finditer(r'<address>(0x[0-9A-F]+)</address>.*?<name>([^<]+)</name>',s,re.S)}
    print('  ', {k:d.get(k) for k in ('nmot_w','rl_w','ub','tevfakge_w','fkkvs_out','te_w','zwout','tmot')})
