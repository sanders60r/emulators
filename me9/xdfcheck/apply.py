import check,xdfparse,re,pickle,sys,collections,json
import select as S
NOTE_DATE='15 Dec 2026'
FIX,ADD,CONF=S.sel()
TRANSPOSE={'KFMIVERLMT','KFNWTMA','KFNWTME'}
o=pickle.load(open('check.pkl','rb'))
log=collections.defaultdict(list)
def set_addr(block, role, new):
    """Replace mmedaddress of the given role inside one table/constant block."""
    if role=='z' and block.startswith('<XDFCONSTANT'):
        return re.sub(r'(<EMBEDDEDDATA[^>]*?mmedaddress=")0x[0-9A-Fa-f]+(")', lambda m:m.group(1)+'0x%X'%new+m.group(2), block, count=1)
    pat=re.compile(r'(<XDFAXIS id="%s"[^>]*>\s*<EMBEDDEDDATA[^>]*?mmedaddress=")0x[0-9A-Fa-f]+(")'%role)
    out,n=pat.subn(lambda m:m.group(1)+'0x%X'%new+m.group(2), block, count=1)
    assert n==1,(role,block[:200])
    return out
def add_note(block, text):
    if '<description>' in block:
        return block.replace('</description>',' '+text+'</description>',1)
    return block.replace('</title>','</title><description>'+text+'</description>',1)
def esc(s): return s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
def run(prog, write=True):
    path=check.XD+'\\'+check.XDF[prog]+'.xdf'
    src=open(path,encoding='latin-1',newline='').read()
    _,T=xdfparse.parse(path)
    byname=collections.defaultdict(list)
    for t in T: byname[t['title'].split(' - ')[0].strip()].append(t)
    edits=[]   # (start,end,newtext)
    rows={u:(st,i) for u,ti,k,st,i in o[prog]}
    for t in T:
        name=t['title'].split(' - ')[0].strip()
        a,b=t['span']; blk=src[a:b]; new=blk
        if name in FIX[prog] and len(byname[name])==1:
            d=FIX[prog][name]
            ch=[]
            for role,addr in d['new'].items():
                if d['cur'].get(role)!=addr:
                    new=set_addr(new,role,addr); ch.append('%s 0x%X -> 0x%X'%(role,d['cur'].get(role),addr))
            new=add_note(new,'[ME9 check %s: %s. Evidence: the code that reads this object in %s matches this program\'s code at a unique site, which references the new address; the old address has no code reference%s.]'%(NOTE_DATE,', '.join(ch),'/'.join(d['donors']),' and its record header does not match' if d.get('oldval') is False else ' and is not read in the engine run'))
            log['fixed'].append((name,ch,d['donors']))
        if name in TRANSPOSE and t['kind']=='TABLE' and rows.get(t['uid'],('',))[0]=='transposed?':
            m=re.search(r'(<XDFAXIS id="z">\s*<EMBEDDEDDATA mmedtypeflags=")0x([0-9A-Fa-f]+)(")',new)
            fl=int(m.group(2),16); nf=fl&~4
            new=new[:m.start()]+m.group(1)+'0x%X'%nf+m.group(3)+new[m.end():]
            new=add_note(new,'[ME9 check %s: orientation fixed (z flags 0x%X -> 0x%X, row-major). The record stores the y axis first; the firmware map lookup indexes data as first-axis*count2 + second-axis, so rows follow the y axis.]'%(NOTE_DATE,fl,nf))
            log['transposed'].append(name)
        # axis address 0 -> index axis
        if t['kind']=='TABLE':
            for ax in ('x','y'):
                if t.get(ax) and t[ax].get('addr')==0:
                    new2=re.sub(r'(<XDFAXIS id="%s"[^>]*>\s*<EMBEDDEDDATA[^>]*?) mmedaddress="0x0"'%ax, r'\1', new, count=1)
                    if new2!=new:
                        new=add_note(new2,'[ME9 check %s: %s axis pointed at flash address 0 (boot code); removed so the axis shows indexes. The firmware gives this curve a fixed axis.]'%(NOTE_DATE,ax)); log['axis0'].append((name,ax))
        # KFTKRVFN-type: y axis one byte early (16-bit header counts nx,ny; y follows x)
        st,i=rows.get(t['uid'],('',{}))
        if st=='dims?' and t['kind']=='TABLE' and t.get('y') and t['y'].get('addr') and t['x'].get('addr'):
            x=t['x']; y=t['y']; f=FF[prog]
            xa,ya=x['addr'],y['addr']; xe=xa+x['count']*x['bits']//8
            import struct
            if x['bits']==16 and y['bits']==16 and ya==xe-1 and struct.unpack_from('>H',f,xa-4)[0]==x['count'] and struct.unpack_from('>H',f,xa-2)[0]==y['count'] and t['z']['addr']==xe+2*y['count']:
                new=set_addr(new,'y',xe)
                new=add_note(new,'[ME9 check %s: y axis 0x%X -> 0x%X. Record header at 0x%X holds 16-bit counts %d, %d; the y axis starts right after the %d-point x axis and ends where the data starts.]'%(NOTE_DATE,ya,xe,xa-4,x['count'],y['count'],x['count']))
                log['fixed'].append((name,['y 0x%X -> 0x%X'%(ya,xe)],['record header']))
        if new!=blk: edits.append((a,b,new))
    # additions
    maxid=max(int(u,16) for u in re.findall(r'uniqueid="(0x[0-9A-Fa-f]+)"',src))
    adds=[]
    for name,d in sorted(ADD[prog].items()):
        donor=d['donors'][0]
        tA=DON[donor][name][0]; a,b=tA['span']; blk=SRC[donor][a:b]
        for role,addr in d['new'].items(): blk=set_addr(blk,role,addr)
        maxid+=1
        blk=re.sub(r'uniqueid="0x[0-9A-Fa-f]+"','uniqueid="0x%X"'%maxid,blk,count=1)
        blk=add_note(blk,'[added %s by code matching: the code that reads this object in %s matches this program\'s code at a unique site, which references 0x%X%s.]'%(NOTE_DATE,'/'.join(d['donors']),d['new']['z'],'; record header and axis verified here' if d['newval'] else ''))
        adds.append(blk); log['added'].append((name,d['donors'],{k:'%X'%v for k,v in d['new'].items()}))
    out=src
    for a,b,n in sorted(edits,reverse=True): out=out[:a]+n+out[b:]
    i=out.rindex('</XDFFORMAT>')
    if adds: out=out[:i]+'\n  '.join(['']+adds)+'\n'+out[i:]
    if write: open(path,'w',encoding='latin-1',newline='').write(out)
    return log
FF={};SRC={};DON={}
for p in check.XDF:
    FF[p]=check.load(p)[0]
    SRC[p]=open(check.XD+'\\'+check.XDF[p]+'.xdf',encoding='latin-1',newline='').read()
    _,T=xdfparse.parse(check.XD+'\\'+check.XDF[p]+'.xdf')
    DON[p]=collections.defaultdict(list)
    for t in T: DON[p][t['title'].split(' - ')[0].strip()].append(t)
if __name__=='__main__':
    allog={}
    for p in check.XDF:
        log.clear(); run(p, write='--write' in sys.argv)
        allog[p]={k:list(v) for k,v in log.items()}
        print(p,{k:len(v) for k,v in log.items()})
    json.dump(allog,open('applylog.json','w'),indent=1)
