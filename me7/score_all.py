"""Score the build method on every pair where both library XMLs and both bins exist."""
from paths import ARCHIVE, LIBRARY
from score_pair import score
import score20, score40
L=LIBRARY+'/'
F=ARCHIVE+'/Flash Bins/Stock/50-series/'
Q={'QK':(F+'50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin', L+'-2004 identifiers/50QKHJ/50QKHJ'),
   'QH':(F+'50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin', L+'-2004 identifiers/50QHHJ/50QHHJ'),
   'H9Z':(F+'50WRHJ/70WRA/Probable (2 cars)/WinOLS (Volvo V70R (Original) - 359462).bin', L+'2005+ identifiers/50WRHJ_70WRA/70WRA'),
   'H10':(F+'50WRHJ/72WRA/Build A/Volvo S60R V70R 2006 TF80SC_Stock.bin', L+'2005+ identifiers/50WRHJ_72WRA/72WRA'),
   'Z8Z':(F+'50WRHJ/82WRA/Build A/SAMS STOCKASFOUND05.30.bin', L+'2005+ identifiers/50WRHJ_82WRA/82WRA')}
for k in ('GP','GS','LN','LP','LR'): Q[k]=(score40.B[k], L+score40.X[k])
for k in ('KP','KT','NC','NK'): Q[k]=(score20.B[k], score20.X[k])
PAIRS=[('QK','QH'),('H9Z','H10'),('Z8Z','H9Z'),('GP','GS'),('LN','LR'),('LP','LR'),('KP','KT'),('NC','NK')]
if __name__=='__main__':
    for a,b in PAIRS:
        (ba,xa),(bb,xb)=Q[a],Q[b]
        c=score(ba,xa+'_Params.xml',xa+'_PID_RAM.csv',bb,xb+'_Params.xml',xb+'_PID_RAM.csv')
        print('%-4s -> %-4s correct %3d (emulator-only %2d)  wrong %d  disagree %d  unresolved %d'%(a,b,c['correct'],c['emulator-only ok'],c['WRONG'],c['disagree (left out)'],c['unresolved']), flush=True)
