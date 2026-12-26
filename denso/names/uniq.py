import json, sys
w, v = sys.argv[1], int(sys.argv[2])
h=json.load(open('vs_names_%d.json'%v)); D=json.load(open('dids_%s.json'%w))['dids']; S=json.load(open('didsent_%s.json'%w))
out={}
for d,c in sorted(h.items()):
    if d not in D: continue
    L=len(D[d])//2
    cc=sorted({(x[0],tuple(x[1])) for x in c if x[2]==8*L})
    s=S.get(d,{})
    if 1<=len({x[1] for x in cc})<=2 and s.get('len') and s['cover']==s['len']:
        out[d]={'L':L,'cands':cc,'fields':s['fields'],'ans':s['ans']}
json.dump(out,open('uniq_%s.json'%w,'w'),indent=0)
print(w,len(out))
for d,x in out.items(): print(d,x['L'],[c[1] for c in x['cands']][:2],x['fields'][:1])
