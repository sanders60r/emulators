from paths import ARCHIVE, LIBRARY
from score_pair import score
L=LIBRARY+'/'
F=ARCHIVE+'/Flash Bins/'
S=F+'Stock/40-series/'
B={'GP':S+'40GPHJ/L1GPPVD0 - B5204LT 20LT MAN FWD EU/Probable (2 cars)/adrianStock.bin',
   'GS':S+'40GSHJ/81GSU - B5254LT 25LT MAN FWD-AWD EU/Probable (2 cars)/YV1SW595261533848_STOCK_SW.bin',
   'LP':S+'40LPHJ/EALPBVD0 - B5254T2 25LT AUT AWD EU-BLDC/Probable (2 cars)/hunterxc70.bin',
   'LR':S+'40LRHJ/ECLRH - B5254T2 25LT AUT AWD US-BLDC/scottStockdecrypt.bin'}
import glob; B['LN']=glob.glob(F+'40-series/40LNHJ/**/*.bin',recursive=True)[0]
X={'GP':'2005+ identifiers/40GPHJ/40GPHJ','GS':'2005+ identifiers/40GSHJ/40GSHJ','LN':'-2004 identifiers/40LNHJ/40LNHJ','LP':'-2004 identifiers/40LPHJ/40LPHJ','LR':'-2004 identifiers/40LRHJ/40LRHJ'}
def sc(a,b): print(a,'->',b, dict(score(B[a],L+X[a]+'_Params.xml',L+X[a]+'_PID_RAM.csv',B[b],L+X[b]+'_Params.xml',L+X[b]+'_PID_RAM.csv')))
import sys
for p in sys.argv[1:]: sc(*p.split(':'))
