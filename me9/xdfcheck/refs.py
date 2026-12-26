import struct
def sx(v): return v-0x10000 if v&0x8000 else v
def norm(a):
    if 0x400000<=a<0x600000: return a-0x400000
    if 0<=a<0x200000: return a
    return None
LOADS=(32,33,34,35,40,41,42,43,48,49,50,51,36,37,38,39,44,45,46,47)
def static_refs(f, r2, code_end=0x1C0000, window=48, sites=None):
    """Calibration addresses formed by code: r2-relative D-form, lis/addi pairs, registers
    holding such an address used as a load base within a short window, and 32-bit pointers."""
    refs={}
    n=len(f)//4
    W=struct.unpack('>%dI'%n,f[:n*4])
    known={}   # reg -> (index, value)
    for i in range(code_end//4):
        v=W[i]; op=v>>26; rd=(v>>21)&31; ra=(v>>16)&31; imm=v&0xFFFF
        if v==0x4E800020 or op==18: known.clear(); continue
        base=None
        if ra==2 and op in (14,)+LOADS: base=r2
        elif ra in known and i-known[ra][0]<=window: base=known[ra][1]
        if op==15 and ra==0: known[rd]=(i,imm<<16); continue
        if op==15: known.pop(rd,None); continue
        if op in (14,)+LOADS and base is not None:
            ea=(base+sx(imm))&0xFFFFFFFF; a=norm(ea)
            if a is not None and a>=code_end:
                refs.setdefault(a,i*4)
                if sites is not None: sites[i*4]=a
            if op==14: known[rd]=(i,ea)
            elif op not in (36,37,38,39,44,45,46,47): known.pop(rd,None)
            if op in (33,35,41,43,49,51): known[ra]=(i,ea)   # update forms
            continue
        if op in (14,24,25)+LOADS:
            if op in (24,25) and ra in known and rd==ra: pass
            dst = ra if op in (24,25,26,27,28,29) else rd
            if op not in (36,37,38,39,44,45,46,47): known.pop(dst,None)
        elif op==31:
            xo=(v>>1)&0x3FF
            if xo==444 and rd==(v>>11)&31 and rd in known: known[ra]=known[rd]  # mr
            else:
                known.pop(rd,None); known.pop(ra,None)
        elif op in (7,8,10,11,12,13,20,21,23,26,27,28,29):
            known.pop(ra if op in (20,21,23,26,27,28,29) else rd,None)
    for i in range(n):
        a=norm(W[i])
        if a is not None and a>=code_end and (W[i]>>20) in (0x5C,0x5D,0x5E,0x5F,0x1C,0x1D,0x1E,0x1F): refs.setdefault(a,('ptr',i*4))
    return refs
