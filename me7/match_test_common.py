import re
def xml_channels(p):
    s=open(p,encoding='utf-8',errors='ignore').read()
    out=[]
    for m in re.finditer(r'<ECUVariable>(.*?)</ECUVariable>', s, re.S):
        b=m.group(1); g=lambda k:(re.search('<%s>([^<]*)</%s>'%(k,k),b) or [None,None])[1]
        try: a=int(g('address'),16)
        except: continue
        out.append((g('name'), a, g('word')=='true'))
    return out
