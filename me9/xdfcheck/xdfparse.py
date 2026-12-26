import re
def num(s):
    return int(s,16) if s and s.lower().startswith('0x') else int(s) if s else None
def parse(path):
    s=open(path,encoding='latin-1').read()
    out=[]
    for m in re.finditer(r'<XDF(TABLE|CONSTANT) uniqueid="(0x[0-9A-Fa-f]+)"[^>]*>(.*?)</XDF\1>',s,re.S):
        kind,uid,body=m.groups()
        t=re.search(r'<title>(.*?)</title>',body,re.S); title=t.group(1) if t else ''
        rec={'kind':kind,'uid':uid,'title':title,'span':m.span()}
        if kind=='TABLE':
            for a in re.finditer(r'<XDFAXIS id="(\w)"[^>]*>(.*?)</XDFAXIS>',body,re.S):
                aid,ab=a.groups()
                e=re.search(r'<EMBEDDEDDATA([^/]*)/>',ab)
                attrs=dict(re.findall(r'(\w+)="([^"]*)"',e.group(1))) if e else {}
                ic=re.search(r'<indexcount>(\d+)</indexcount>',ab)
                eq=re.search(r'<MATH equation="([^"]*)"',ab)
                lab=re.findall(r'<LABEL index="\d+" value="([^"]*)"',ab)
                emb=re.search(r'<embedinfo type="(\d+)"',ab)
                rec[aid]={'addr':num(attrs.get('mmedaddress')),'bits':num(attrs.get('mmedelementsizebits')),
                  'rows':num(attrs.get('mmedrowcount')),'cols':num(attrs.get('mmedcolcount')),
                  'flags':num(attrs.get('mmedtypeflags')),'count':int(ic.group(1)) if ic else None,
                  'eq':eq.group(1) if eq else None,'labels':lab,'embed':emb.group(1) if emb else None}
        else:
            e=re.search(r'<EMBEDDEDDATA([^/]*)/>',body)
            attrs=dict(re.findall(r'(\w+)="([^"]*)"',e.group(1))) if e else {}
            rec['z']={'addr':num(attrs.get('mmedaddress')),'bits':num(attrs.get('mmedelementsizebits')),'flags':num(attrs.get('mmedtypeflags'))}
        out.append(rec)
    return s,out
