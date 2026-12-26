from collections import Counter
import re
from build_xml import build
from score40 import B, L, X, S
B['GM']=S+'40GMHJ/80GMJVD0 - B5254LT 25LT AUT FWD-AWD EU/Probable (2 cars)/apr19 stock ecu flash.bin'
B['LL']=S+'40LLHJ/E1LLSVD0 - B5254T2 25LT MAN FWD EU BLDC/Probable (2 cars)/KelvinV70T5 ori.bin'
T=lambda k:(B[k], L+X[k]+'_Params.xml', L+X[k]+'_PID_RAM.csv')
jobs={'40GMHJ':(B['GM'], L+'2005+ identifiers/40GMHJ/40GMHJ_PID_RAM.csv', [T('GS'),T('GP')]),
      '40LLHJ':(B['LL'], L+'-2004 identifiers/40LLHJ/40LLHJ_PID_RAM.csv', [T('LN'),T('LP'),T('LR')])}
import sys
for name in sys.argv[1:] or jobs:
    tb,tp,tt=jobs[name]
    rows=build(tb,tp,tt,'out/%s_Params.xml'%name,'out/%s_Params_build_report.csv'%name,name)
    print(name, dict(Counter(r[2] for r in rows)))
    for r in rows:
        if r[2]!='kept': print('   ',r[:3], r[3][:90])
    s=open('out/%s_Params.xml'%name).read()
    d={m.group(2):m.group(1) for m in re.finditer(r'<address>(0x[0-9A-F]+)</address>.*?<name>([^<]+)</name>',s,re.S)}
    print('  ', {k:d.get(k) for k in ('nmot_w','rl_w','ub','tevfakge_w','fkkvs_out','te_w','wped_w','zwout','tmot','pvdks_w')})
