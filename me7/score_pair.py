"""Score build_xml's method on a template->target pair where both XMLs exist."""
from paths import ARCHIVE, LIBRARY
import sys
from collections import Counter
from behave import record
from matcher import match
from match_test_common import xml_channels
import pidport
from build_xml import UNMODELLED
def score(t_bin, t_xml, t_pid, g_bin, g_xml, g_pid, verbose=True):
    A,_=record(open(t_bin,'rb').read()); B,_=record(open(g_bin,'rb').read())
    ta=xml_channels(t_xml); tb={n:a for n,a,w in xml_channels(g_xml)}
    P1=pidport.load(t_pid); P2=pidport.load(g_pid)
    res=match(A,B,[c for c in ta if c[0] in tb], pidport.anchors(P1,P2))
    c=Counter(); detail=[]
    for n,a,w in ta:
        if n not in tb: continue
        beh=res.get(n,(None,0,'-')); b=beh[0] if beh[0] and beh[2].startswith('aligned') and not UNMODELLED.match(n) else None
        p,_=pidport.port(a,P1,P2)
        srcs=set(x for x in (p,b) if x)
        final=srcs.pop() if len(srcs)==1 else None
        if len(set(x for x in (p,b) if x))>1: c['disagree (left out)']+=1; detail.append(('disagree',n,hex(tb[n]),p and hex(p),b and hex(b))); continue
        if final is None: c['unresolved']+=1; continue
        ok=final==tb[n]; c['correct' if ok else 'WRONG']+=1
        if not p and b: c['emulator-only' + (' ok' if ok else ' WRONG')]+=1
        if not ok: detail.append(('WRONG',n,hex(a),hex(final),'truth',hex(tb[n]), 'pid' if p else 'emu'))
    if verbose:
        for d in detail: print('  ',*d)
    return c
if __name__=='__main__':
    L=LIBRARY+'/2005+ identifiers/'
    U=ARCHIVE+'/Flash Bins/Stock/50-series/50WRHJ/'
    print('70WRA(H9Z) -> 72WRA(H10):', score(U+'70WRA/Probable (2 cars)/WinOLS (Volvo V70R (Original) - 359462).bin', L+'50WRHJ_70WRA/70WRA_Params.xml', L+'50WRHJ_70WRA/70WRA_PID_RAM.csv',
        U+'72WRA/Build A/Volvo S60R V70R 2006 TF80SC_Stock.bin', L+'50WRHJ_72WRA/72WRA_Params.xml', L+'50WRHJ_72WRA/72WRA_PID_RAM.csv'))
    print('82WRA(Z8Z) -> 70WRA(H9Z):', score(U+'82WRA/Build A/SAMS STOCKASFOUND05.30.bin', L+'50WRHJ_82WRA/82WRA_Params.xml', L+'50WRHJ_82WRA/82WRA_PID_RAM.csv',
        U+'70WRA/Probable (2 cars)/WinOLS (Volvo V70R (Original) - 359462).bin', L+'50WRHJ_70WRA/70WRA_Params.xml', L+'50WRHJ_70WRA/70WRA_PID_RAM.csv'))
