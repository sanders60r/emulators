import pickle,collections,sys
o=pickle.load(open(sys.argv[1],'rb'))
c=collections.Counter()
for x in o:
  if x['res']:
    pr,df,op,peq,ev=x['res']; c[(tuple(pr),tuple(df),tuple(op))]+=1
for k,v in c.most_common():print(v,k)
for x in o[:int(sys.argv[2])]:
  if x['res']: print(x['name'],x['part'],x['cur'],x['info']['bits'],x['info']['signed'],'|',x['wrong'][:90],'\n   ->',x['res'][:4],x['res'][4][:300])
