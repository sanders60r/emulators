import check,refs,port,collections,pickle,xdfparse,struct
progs=list(check.XDF)
class Ctx:
    def __init__(s):
        s.P={};s.BY={};s.T={};s.S={};s.F={};s.C={}
        for p in progs:
            f,C,R=check.load(p); sites={}
            refs.static_refs(f,check.R2.get(p,0x5CB1F0),sites=sites)
            s.P[p]=port.Prog(f,R,sites); s.P[p].build(); s.F[p]=f; s.C[p]=C
            by=collections.defaultdict(list)
            for a,b in sites.items(): by[b].append(a)
            s.BY[p]=by
            src,T=xdfparse.parse(check.XD+'\\'+check.XDF[p]+'.xdf'); s.S[p]=src
            s.T[p]=collections.defaultdict(list)
            for t in T: s.T[p][t['title'].split(' - ')[0].strip()].append(t)
    def port1(s,a,b,addr,near=()):
        """Port one address of program a to program b: directly if code references it, else via a
        referenced address within 8 bytes before it (same record)."""
        for k in range(0,9):
            ka=addr-k
            if ka in s.BY[a]:
                r=port.port_addr(s.P[a],s.P[b],ka,s.BY[a])
                if r and r[3]==1: return r[0]+k, ka, r[2]
                return None
        return None
def addrs(t):
    out={'z':t['z']['addr']}
    for ax in ('x','y'):
        a=t.get(ax)
        if a and a.get('addr'): out[ax]=a['addr']
    return out
def rd(f,a,b): return f[a] if b==8 else struct.unpack_from('>H',f,a)[0]
def validate(f,t,new):
    """Structural check of a table at new addresses in image f. True/False/None(no check possible)."""
    res=None
    for ax in ('x','y'):
        a=t.get(ax)
        if not a or ax not in new: continue
        xa=new[ax]; bw=a['bits']//8; n=a['count']
        if xa<0x1C0000 or xa+bw*n>0x200000: return False
        vals=[rd(f,xa+bw*i,bw*8) for i in range(n)]
        sv=[v-(1<<(8*bw)) if v>=1<<(8*bw-1) else v for v in vals]
        mono=all(q>p for p,q in zip(vals,vals[1:])) or all(q>p for p,q in zip(sv,sv[1:]))
        cnt= f[xa-1]==n or (bw==2 and (rd(f,xa-2,16)==n or (f[xa-2]==n and f[xa-1]==0)))
        # map header [n1][n2] before first axis
        if not cnt and 'x' in new and 'y' in new:
            fa=min(new['x'],new['y']); 
            cnt = xa==fa and (f[fa-2] in (n,) or rd(f,fa-4,16)==n) or xa!=fa and (f[fa-1]==n or rd(f,fa-2,16)==n or f[fa-3]==n)
        if not (mono and cnt): return False
        res=True
    z=t['z']; 
    if new['z']<0x1C0000 or new['z']>=0x200000: return False
    return res
def port_table(ctx,a,b,t):
    new={}; ev=[]
    for role,addr in addrs(t).items():
        if addr is None or addr<=0: continue
        r=ctx.port1(a,b,addr)
        if r is None:
            # same record as another role already ported?
            continue
        new[role]=r[0]; ev.append((role,addr,r[0],r[1],r[2]))
    # roles not directly ported: carry by delta from a ported role in the same record (within 64 bytes)
    A=addrs(t)
    for role,addr in A.items():
        if role in new or addr is None or addr<=0: continue
        for r2,a2 in A.items():
            if r2 in new and a2 and abs(a2-addr)<=96:
                new[role]=new[r2]+(addr-a2); ev.append((role,addr,new[role],'delta',r2)); break
    if set(new)!={k for k,v in A.items() if v and v>0}: return None,ev
    return new,ev
