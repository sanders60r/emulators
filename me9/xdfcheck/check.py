import sys,os,struct,pickle,array,collections,json
sys.path.insert(0,r'D:\Foundation\emulators\me9'); import enginerun
import xdfparse,refs
XD=r'D:\Foundation\Sanders_Auto_XDF_Picker\XDF_definitions'
XDF={'P010BB00':'ME9_V50_S04318','P010C900':'ME9_P1_1X25T05_P010C900','P010CA10':'ME9_P1_25T_S11857','P010D500':'ME9_P1_25T_S13190','P010D600':'ME9_P1_1X25T06_P010D600','P010E300':'ME9_P1_25T_S17576','P010E500':'ME9_C30_1X25T07_P010E500','P010G210':'ME9_C30_S27442'}
R2={'P010BB00':0x5C9FF0}
def load(prog):
    path=dict(enginerun.programs())[prog]; f=open(path,'rb').read()
    C=array.array('I',pickle.load(open(os.path.join(os.environ['TEMP'],'me9probe','fmap_%s.pkl'%prog),'rb'))[0])
    R=refs.static_refs(f,R2.get(prog,0x5CB1F0))
    return f,C,R
def check(prog):
    f,C,R=load(prog)
    s,T=xdfparse.parse(os.path.join(XD,XDF[prog]+'.xdf'))
    def rd(a,b): return f[a] if b==8 else struct.unpack_from('>H',f,a)[0] if b==16 else struct.unpack_from('>I',f,a)[0]
    rows=[]
    for t in T:
        z=t['z']; za=z['addr']; zb=(z['bits'] or 8)//8
        if za is None: rows.append((t,'noaddr',{})); continue
        x=t.get('x',{}); y=t.get('y',{})
        if t['kind']=='CONSTANT': n=1
        else:
            n=(z.get('rows') or 1)*(z.get('cols') or 1)
        zl=n*zb
        info={'zlen':zl}
        start=za; dims=None
        xa=x.get('addr') if x else None; ya=y.get('addr') if y else None
        orient=None
        if xa is not None:
            xb=x['bits']//8; nx=x['count']
            if ya is None:
                start=xa-xb
                dims = rd(start,xb*8)==nx or (xb==2 and f[start]==nx and f[start+1]==0) or f[xa-1]==nx
                info['hdr']=rd(start,xb*8)
            else:
                yb=y['bits']//8; ny=y['count']
                # first axis in memory
                if xa<ya: fa,fb,fn,sa,sb,sn,first=xa,xb,nx,ya,yb,ny,'x'
                else: fa,fb,fn,sa,sb,sn,first=ya,yb,ny,xa,xb,nx,'y'
                end1=fa+fn*fb
                adj = sa in (end1, end1+(end1&1))
                if adj:
                    dims=False
                    for st,w in ((fa-2,1),(fa-4,2),(fa-4,1)):
                        if w==1 and st==fa-4 and not (f[fa-3]==0 and f[fa-1]==0): continue
                        n1=f[st] if w==1 else rd(st,16); n2=f[st+1] if (w==1 and st==fa-2) else (f[st+2] if w==1 else rd(st+2,16))
                        if n1==fn and n2==sn: dims=True; start=st; break
                    info['hdr']=(f[fa-2],f[fa-1])
                    if not dims and (rd(fa-fb,fb*8)==fn or f[fa-1]==fn) and (rd(sa-sb,sb*8)==sn or f[sa-1]==sn):
                        dims=True; adj=False; start=None
                    zrow = (z['flags'] or 0)&4==0
                    # firmware data index = i_first*n_second + i_second  -> rows = first axis
                    rows_axis = 'y' if zrow else 'x'
                    orient = (rows_axis==first) or fn==1 or sn==1 if adj else None
                else:
                    dims = (rd(xa-xb,xb*8)==nx or f[xa-1]==nx) and (rd(ya-yb,yb*8)==ny or f[ya-1]==ny)
                    start=None
        info['orient']=orient
        cand=[a for a in (start,xa,za,(xa-1 if xa else None),(xa-2 if xa else None)) if a is not None]
        ref=any(a in R for a in cand) or any(a in R for a in range(za,za+zl))
        read=any(C[a] for a in range(za,za+zl))
        axread=xa is not None and any(C[a] for a in range(xa,xa+(x['count'] or 1)*(x['bits']//8)))
        info['startref']= start is not None and start in R
        info.update(ref=ref,read=read,axread=axread,dims=dims,start=start)
        if dims is False: st='dims?'
        elif orient is False: st='transposed?'
        elif ref or read or axread: st='ok'
        else: st='unverified'
        rows.append((t,st,info))
    return rows
if __name__=='__main__':
    out={}
    for prog in (sys.argv[1:] or XDF):
        rows=check(prog)
        c=collections.Counter(st for t,st,i in rows)
        c2=collections.Counter((st,i.get('ref'),i.get('read')) for t,st,i in rows if st=='ok')
        print(prog,dict(c),dict(c2))
        out[prog]=[(t['uid'],t['title'],t['kind'],st,{k:v for k,v in i.items()}) for t,st,i in rows]
    pickle.dump(out,open('check.pkl','wb'))
