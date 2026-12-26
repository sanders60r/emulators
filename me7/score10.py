from paths import ARCHIVE, LIBRARY
import glob, sys
from score_pair import score
L=LIBRARY+'/-2004 identifiers/'
S=ARCHIVE+'/Flash Bins/'
g=lambda pat: glob.glob(S+pat)[0]
B={'ER':g('Stock/10-series/10ERHJ/10ER0000/andrew_00r_hilton.bin'),'EV':g('10-series/10EVHJ/ZDEVI*/2002_C70.bin'),
   'EN':g('10-series/10ENFP/E0ENC*/B5234T3*.bin'),'EP':g('10-series/10EPFP/E0EPA*/*BF74.bin'),'EQ':g('10-series/10EQHJ/Y1EQH/*.bin'),
   'J0':g('10-series/10J0MG/15*/*.bin'),'R1':g('10-series/10R1HJ/10R10000/StockBin.bin'),'L0':g('10-series/10L0MH/*/Volvo V70_23_T5ori.bin'),
   'N0':g('10-series/10N0MH/15*/*.bin'),'MM':g('10-series/10MMHJ/*/flash.bin'),'MQ':g('10-series/10MQHJ/*/04-C70-2.4-Man_complete.bin')}
N={'ER':'10ERHJ','EV':'10EVHJ','EN':'10ENFP','EP':'10EPFP','EQ':'10EQHJ','J0':'10J0MG','R1':'10R1HJ','L0':'10L0MH','N0':'10N0MH','MM':'10MMHJ','MQ':'10MQHJ'}
X={k:L+'%s/%s'%(n,n) for k,n in N.items()}
def sc(a,b):
    c=score(B[a],X[a]+'_Params.xml',X[a]+'_PID_RAM.csv',B[b],X[b]+'_Params.xml',X[b]+'_PID_RAM.csv')
    print('%s -> %s correct %d (emulator-only %d) wrong %d disagree %d unresolved %d'%(a,b,c['correct'],c['emulator-only ok'],c['WRONG'],c['disagree (left out)'],c['unresolved']), flush=True)
if __name__=='__main__':
    for p in sys.argv[1:]: sc(*p.split(':'))
