import re,json,glob,check,xdfparse,collections
PAGES=['FKKVS_Correction/FKKVS_Correction.html','FKKVS_Correction/FKKVS_Correction_Flex.html','FKKVS_Correction/Injector_Base_Correction.html','LDRPID_Precontrol_Generator/LDRPID_Boost_Suite.html','LDRPID_Precontrol_Generator/LDRPID_Precontrol_Generator.html','KFZW_Knock_Blender/KFZW_Knock_Blender.html']+['Antler/CalibrationTools/'+x for x in ('FKKVS_Correction.html','Injector_Base_Correction.html','KFZW_Knock_Blender.html','LDRPID_Boost_Suite.html')]
KEY={v:k for k,v in check.XDF.items()}
def balanced(s,i):
    d=0;q=False
    for j in range(i,len(s)):
        c=s[j]
        if q:
            if c=='\\': continue
            if c=='"': q=False
        elif c=='"': q=True
        elif c=='{': d+=1
        elif c=='}':
            d-=1
            if d==0: return s[i:j+1]
def entries(text):
    out={}
    for m in re.finditer(r'"(ME9_[A-Za-z0-9_]+)"\s*:\s*\{',text):
        js=balanced(text,m.end()-1)
        try: out.setdefault(m.group(1),[]).append(json.loads(js))
        except Exception as e: out.setdefault(m.group(1),[]).append(('unparsed',js[:200]))
    return out
def ints(o,path=''):
    if isinstance(o,dict):
        for k,v in o.items(): yield from ints(v,path+'.'+k)
    elif isinstance(o,list):
        for i,v in enumerate(o): yield from ints(v,path+'[%d]'%i)
    elif isinstance(o,int) and 0x1C0000<=o<0x200000: yield path,o
if __name__=='__main__':
    XA={}
    for p,x in check.XDF.items():
        _,T=xdfparse.parse(check.XD+'\\'+x+'.xdf'); A={}
        for t in T:
            n=t['title'].split(' - ')[0].strip()
            for r in ('z','x','y'):
                a=(t.get(r) or {}).get('addr')
                if a: A.setdefault(a,[]).append((n,r))
        XA[p]=A
    for pg in PAGES:
        text=open('D:/Foundation/'+pg,encoding='utf-8').read()
        E=entries(text)
        for k,lst in E.items():
            if k not in KEY: continue
            p=KEY[k]
            for e in lst:
                if isinstance(e,tuple): print(pg,k,'UNPARSED',e[1][:80]); continue
                for path,a in ints(e):
                    hit=XA[p].get(a)
                    if not hit: print(pg.split('/')[-1],p,path,'%X'%a,'NOT AN XDF ADDRESS')
