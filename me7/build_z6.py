from paths import ARCHIVE, LIBRARY
from collections import Counter
from build_xml import build
L=LIBRARY+'/2005+ identifiers/'
U=ARCHIVE+'/Flash Bins/Stock/50-series/50WRHJ/'
T=[(U+'82WRA/Build A/SAMS STOCKASFOUND05.30.bin', L+'50WRHJ_82WRA/82WRA_Params.xml', L+'50WRHJ_82WRA/82WRA_PID_RAM.csv'),
   (U+'70WRA/Probable (2 cars)/WinOLS (Volvo V70R (Original) - 359462).bin', L+'50WRHJ_70WRA/70WRA_Params.xml', L+'50WRHJ_70WRA/70WRA_PID_RAM.csv'),
   (U+'72WRA/Build A/Volvo S60R V70R 2006 TF80SC_Stock.bin', L+'50WRHJ_72WRA/72WRA_Params.xml', L+'50WRHJ_72WRA/72WRA_PID_RAM.csv')]
rows=build(U+'82WRA/Build B/stock read out.bin', L+'50WRHJ_Z6/50WRHJ-Z6_PID_RAM.csv', T, 'out/50WRHJ-Z6_Params.xml','out/50WRHJ-Z6_Params_build_report.csv','50WRHJ-Z6')
print(Counter(r[2] for r in rows))
for r in rows:
    if r[2]!='kept': print('  ',r)
import re
s=open('out/50WRHJ-Z6_Params.xml').read()
d={m.group(2):m.group(1) for m in re.finditer(r'<address>(0x[0-9A-F]+)</address>.*?<name>([^<]+)</name>',s,re.S)}
print({k:d.get(k) for k in ('nmot_w','rl_w','ub','tevfakge_w','fkkvs_out','te_w','wped_w','zwout')})
