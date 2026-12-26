import struct,collections
def mask(v):
    op=v>>26
    if op in (18,): return v&0xFC000003
    if op==16: return v&0xFFFF0003
    if op in (14,15,32,33,34,35,40,41,42,43,48,49,50,51,36,37,38,39,44,45,46,47,24,25,28,29,10,11,7,8,12,13): return v&0xFFFF0000
    return v
class Prog:
    def __init__(s,f,R,sites,code_end=0x1C0000):
        s.f=f; s.R=R; s.sites=sites
        n=code_end//4
        s.W=struct.unpack('>%dI'%n,f[:n*4]); s.M=[mask(v) for v in s.W]
        s.idx=None
    def key(s,i,lo,hi): return tuple(s.M[i+lo:i+hi])
    def build(s,lo=-4,hi=4):
        s.idx=collections.defaultdict(list); s.lo,s.hi=lo,hi
        for site in s.sites:
            i=site//4
            if i+lo<0 or i+hi>len(s.M): continue
            s.idx[s.key(i,lo,hi)].append(site)
def match(A,B,a_site):
    """B site matching A's reference site (unique masked window)."""
    i=a_site//4
    k=A.key(i,B.lo,B.hi)
    c=B.idx.get(k,[])
    return c[0] if len(c)==1 else None
def port_addr(A,B,addr,by_addr):
    """Map an address of A to B via every code site in A that references it. Returns (b_addr, n_sites, n_agree) or None."""
    out=collections.Counter(); n=0
    for site in by_addr.get(addr,()):
        n+=1
        b=match(A,B,site)
        if b is not None: out[B.sites[b]]+=1
    if not out: return None
    (b,c),=out.most_common(1)
    return b,n,c,len(out)
