import sys,os,re,json,collections,xml.etree.ElementTree as ET
sys.path.insert(0,r'D:\Foundation\emulators\me9'); import logcheck
LIB=logcheck.LIB
FILES=['me9_master.xml','me9_fueling.xml','me9_ldrpid.xml','me9v8_corrected.xml',
       r'ME9 P1\Identifiers 2006 on\ME9_2006on_Identifiers_Params.xml',r'ME9 P1\Identifiers 2004-2005\ME9_2004-2005_Identifiers_Params.xml']
def parse(path):
    txt=open(os.path.join(LIB,path),encoding='utf-8').read()
    out=[]
    for blk in re.findall(r'<ECUVariable>(.*?)</ECUVariable>',txt,re.S):
        g=lambda k:(re.search(r'<%s>(.*?)</%s>'%(k,k),blk,re.S) or [None,None])[1]
        a=int(g('address'),16)
        pid = a & 0xFFFF if a>=0x1D000000 else a
        size = 2 if (g('word')=='true' or g('bitlength')=='16') else 1
        name=(g('name') or '').split()[0]
        out.append(dict(pid='0x%04X'%pid,name=name,size=size,factor=g('factor'),signed=(g('signed')=='true' or g('type')=='sig')))
    return out
runs={p:logcheck.Run(sys.argv[1],p) for p in logcheck.PROGS}
pids={p:logcheck.load_pid(logcheck.PROGS[p][0])[1] for p in logcheck.PROGS}
res={}
for fn in FILES:
    ch=parse(fn); rows=[]
    progs=['P010BB00'] if '2004-2005' in fn else [p for p in logcheck.PROGS if (p!='P010BB00' or '2006' not in fn)]
    for c in ch:
        r=dict(c); r['progs']={}
        for p in progs:
            x=pids[p].get(c['pid'])
            if not x: r['progs'][p]='no identifier'; continue
            bn=(x['Bosch name'] or '').lower()
            if not x['RAM address'].startswith('0x'): r['progs'][p]='identifier not RAM (%s)'%x['Source in ECU']; continue
            a=int(x['RAM address'],16); n=2 if x['RAM access']=='word' else 1
            w,pc=runs[p].written(a,n); dv=len(set(runs[p].values(a,n)))
            flags=[]
            if n!=c['size']: flags.append('size %d in table, %d in file'%(n,c['size']))
            if bn and c['name'].lower().rstrip('_w')!=bn.rstrip('_w') and c['name'].lower()!=bn: flags.append('table name %s'%x['Bosch name'])
            if not w: flags.append('not written in engine run')
            r['progs'][p]=dict(addr='0x%06X'%a,written=w,distinct=dv,flags=flags)
        rows.append(r)
    res[fn]=rows
    c2=collections.Counter()
    for r in rows:
        for p,v in r['progs'].items():
            if isinstance(v,str): c2[v.split(' (')[0]]+=1
            else:
                c2['ok' if not v['flags'] else 'flagged']+=1
    print(fn,len(ch),dict(c2))
json.dump(res,open('idcheck.json','w'),indent=1)
for fn,rows in res.items():
    for r in rows:
        fl=collections.defaultdict(list)
        for p,v in r['progs'].items():
            if isinstance(v,dict) and v['flags']: fl['; '.join(v['flags'])].append(p)
            elif isinstance(v,str): fl[v].append(p)
        for k,ps in fl.items(): print('  ',os.path.basename(fn),r['pid'],r['name'],k,ps if len(ps)<8 else 'all')
