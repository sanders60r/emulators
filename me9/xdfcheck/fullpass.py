import porttab,pickle,collections,time
ctx=porttab.Ctx()
def rng(t,new=None):
    A=new or porttab.addrs(t); out=[]
    z=t['z']; n=(z.get('rows') or 1)*(z.get('cols') or 1); b=(z['bits'] or 8)//8
    out.append((A['z'],A['z']+n*b))
    for ax in ('x','y'):
        if ax in A and t.get(ax):
            out.append((A[ax],A[ax]+t[ax]['count']*(t[ax]['bits']//8)))
    return out
OUT={}
for b in porttab.progs:
    # occupied data ranges in B
    occ=[]
    for name,lst in ctx.T[b].items():
        for t in lst:
            z=t['z']
            if z['addr'] and z['addr']>0:
                n=(z.get('rows') or 1)*(z.get('cols') or 1); occ.append((z['addr'],z['addr']+n*((z['bits'] or 8)//8),name))
    occ.sort()
    import bisect
    starts=[o[0] for o in occ]
    def overlaps(lo,hi,name):
        i=bisect.bisect_right(starts,hi)
        for s,e,n in occ[max(0,i-40):i]:
            if s<hi and lo<e and n!=name: return n
        return None
    names=set().union(*[set(ctx.T[a]) for a in porttab.progs])
    rows={}
    for name in names:
        votes=collections.Counter(); ev={}
        for a in porttab.progs:
            if a==b or name not in ctx.T[a] or len(ctx.T[a][name])!=1: continue
            t=ctx.T[a][name][0]
            new,e=porttab.port_table(ctx,a,b,t)
            if new: 
                key=tuple(sorted(new.items())); votes[key]+=1; ev.setdefault(key,[]).append(a)
        if not votes: continue
        have = name in ctx.T[b] and len(ctx.T[b][name])==1
        top,c=votes.most_common(1)[0]; new=dict(top)
        donor=ev[top][0]; tA=ctx.T[donor][name][0]
        val=porttab.validate(ctx.F[b],tA,new)
        if have:
            tB=ctx.T[b][name][0]; cur=porttab.addrs(tB)
            cur={k:v for k,v in cur.items() if v and v>0}
            if {k:cur.get(k) for k in new}==new: rows[name]=('agree',c,len(votes),None)
            else:
                oldref = cur.get('z') in ctx.P[b].R
                oldval = porttab.validate(ctx.F[b],tB,cur)
                zz=tB['z']; nz=(zz.get('rows') or 1)*(zz.get('cols') or 1)*((zz['bits'] or 8)//8)
                oldread = cur.get('z') is not None and any(ctx.C[b][a] for a in range(cur['z'],cur['z']+nz))
                newread = any(ctx.C[b][a] for a in range(new['z'],new['z']+nz))
                rows[name]=('conflict',c,len(votes),dict(new=new,cur=cur,donors=ev[top],oldref=oldref,oldval=oldval,oldread=oldread,newread=newread,newval=val,alt={str(k):v for k,v in votes.items()}))
        else:
            ov=None
            for lo,hi in rng(tA,new):
                ov=ov or overlaps(lo,hi,name)
            rows[name]=('missing',c,len(votes),dict(new=new,donors=ev[top],newval=val,overlap=ov))
    OUT[b]=rows
    cc=collections.Counter(v[0] for v in rows.values())
    print(b,dict(cc),flush=True)
pickle.dump(OUT,open('fullpass.pkl','wb'))
