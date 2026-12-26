import pickle,collections
OUT=pickle.load(open('fullpass.pkl','rb'))
import check,xdfparse
PRESENT={}
for _p,_x in check.XDF.items():
    _,_T=xdfparse.parse(check.XD+'\\'+_x+'.xdf'); PRESENT[_p]={t['title'].split(' - ')[0].strip() for t in _T}
def sel():
    FIX={};ADD={};CONF={}
    for b,rows in OUT.items():
        FIX[b]={};ADD[b]={};CONF[b]={}
        for n,(k,c,nv,d) in rows.items():
            if k=='conflict':
                others=sum(v for kk,v in d['alt'].items())-c
                same_roles=set(d['new'])==set(d['cur'])
                geom_ok = not ('x' in d['cur'] and d['cur'].get('x')==d['cur'].get('z'))
                unused_old = not d['oldref'] and not d['oldread']
                if not (same_roles and geom_ok): CONF[b][n]=(c,nv,d)
                elif d['newval'] is True and c>=2 and c>others and (d['oldval'] is False or unused_old): FIX[b][n]=d
                elif d['newval'] is None and c>=3 and nv==1 and unused_old: FIX[b][n]=d
                else: CONF[b][n]=(c,nv,d)
            elif k=='missing':
                if d['overlap'] or n in PRESENT.get(b,()): continue
                if d['newval'] is True or (d['newval'] is None and c>=2 and nv==1): ADD[b][n]=d
    return FIX,ADD,CONF
if __name__=='__main__':
    FIX,ADD,CONF=sel()
    for b in OUT: print(b,'fix',len(FIX[b]),'add',len(ADD[b]),'conflict-left',len(CONF[b]))
    for b in ('P010E500',):
        for n,d in sorted(FIX[b].items()): print(' FIX',n,{k:'%X'%v for k,v in d['cur'].items()},'->',{k:'%X'%v for k,v in d['new'].items()},d['donors'],d['newval'],d['oldval'],d['oldref'])
        for n,(c,nv,d) in sorted(CONF[b].items())[:60]: print(' CONF',n,c,nv,{k:'%X'%v for k,v in d['cur'].items()},'->',{k:'%X'%v for k,v in d['new'].items()},d['newval'],d['oldval'],d['oldref'])
