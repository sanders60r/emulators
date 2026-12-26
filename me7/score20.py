from paths import ARCHIVE, LIBRARY
import glob, sys
from score_pair import score
L=LIBRARY+'/-2004 identifiers/'
S=ARCHIVE+'/Flash Bins/Stock/20-series/'
g=lambda pat: glob.glob(S+pat)[0]
B={'FW':g('20FWHJ/81*/*.bin'),'FQ':g('20FQMA/*/*/*.bin'),'KP':g('20KPSC/*/*/*.bin'),
   'KS':g('20KSHJ/GCKSP*/*/*.bin'),'KT':g('20KTHJ/K0KTC*/*.bin'),'NC':g('20NCHJ/*/*.bin'),'NK':g('20NKHJ/*/*.bin')}
X={k:L+'%s/%s'%(n,n) for k,n in (('FW','20FWHJ'),('FQ','20FQMA'),('KP','20KPSC'),('KS','20KSHJ'),('KT','20KTHJ'),('NC','20NCHJ'),('NK','20NKHJ'))}
def sc(a,b): print(a,'->',b, dict(score(B[a],X[a]+'_Params.xml',X[a]+'_PID_RAM.csv',B[b],X[b]+'_Params.xml',X[b]+'_PID_RAM.csv')), flush=True)
if __name__=='__main__':
    for p in sys.argv[1:]: sc(*p.split(':'))
