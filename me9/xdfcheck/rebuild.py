import re,json,gzip,base64,os,sys
D=r'D:\Foundation\Sanders_Auto_XDF_Picker'+'\\'
keys=sys.argv[1].split(',')
h=open(D+'Sanders_Auto_XDF_Picker.html',encoding='utf-8',newline='').read()
i=h.index('const DEFS='); j=h.index('const OFFS=')
seg=h[i+len('const DEFS='):j]; tail=seg[len(seg.rstrip()):]; core=seg.rstrip()
assert core.endswith(';'); H=json.loads(core[:-1]); assert json.dumps(H)==core[:-1]
s=open(D+'xdf_picker.py',encoding='utf-8',newline='').read()
m=re.search(r'^DEFS=(\{.*\})$',s,re.M); P=json.loads(m.group(1)); assert json.dumps(P)==m.group(1)
tot0=sum(v['objects'] for v in H.values())
for k in keys:
    data=open(D+'XDF_definitions\\'+k+'.xdf','rb').read()
    gz=base64.b64encode(gzip.compress(data,compresslevel=9,mtime=0)).decode()
    n=sum(len(re.findall(rb'<'+t+rb'\b',data)) for t in (b'XDFTABLE',b'XDFCONSTANT',b'XDFFLAG',b'XDFFUNCTION',b'XDFPATCH',b'XDFCHECKSUM'))
    print(k,H[k]['objects'],'->',n)
    H[k]['gz']=gz; H[k]['objects']=n; H[k]['date']='12-15-26'; P[k]=gz
tot1=sum(v['objects'] for v in H.values())
h2=h[:i]+'const DEFS='+json.dumps(H)+';'+tail+h[j:]
s2=s[:m.start(1)]+json.dumps(P)+s[m.end(1):]
open(D+'Sanders_Auto_XDF_Picker.html','w',encoding='utf-8',newline='').write(h2)
open(D+'xdf_picker.py','w',encoding='utf-8',newline='').write(s2)
print('objects',tot0,'->',tot1)
