from paths import ARCHIVE, LIBRARY
import re, sys, glob, fastemu, c167dis as D
U=ARCHIVE+'/Flash Bins/Stock/50-series/'
import os
bins={'50GPHJ':'gphj.bin'} if os.path.exists('gphj.bin') else {}
for p in glob.glob(U+'**/*.bin', recursive=True):
    parts=p.replace('\\','/').split('50-series/')[1].split('/')
    bins[parts[0]+':'+(parts[1][:5])+(':'+parts[2][:7] if parts[0]=='50WRHJ' else '')]=p
def nmot_addr(f):
    m=re.search(re.escape(bytes.fromhex('e6f5000ee6f22707')), f)
    if not m: return None
    rd=lambda a:f[a]; a=m.start()
    seen=False
    for k in range(14):
        t,s=D.dis(rd,a); a+=s
        if t.startswith('DIVLU'): seen=True
        if seen and t.startswith('MOV [') and t.endswith('R2'): return int(t[5:9],16)
    return None
for name,p in sorted(bins.items()):
    f=open(p,'rb').read()
    na=nmot_addr(f)
    e=fastemu.make(f); e.set_ignore_srst(True)
    e.adc(5,716); e.adc(13,0xC0)
    e.pin_in('P2', e.pin_in('P2') | 1 << 10)   # KL15 (key on): without it the ECU boots into after-run and never arms the crank interrupts
    e.run(20_000_000)
    ram=bytes(e.cpu.extram[:0x10000])
    ids=[m.group().decode() for m in re.finditer(rb'(?:7019[0-9A-Z ]{3,6}ME70[0-9]{11})|(?:[0-9A-F]{2}[A-Z]{3,6}C)\b', ram)][:2]
    st=e.int_stats(); srst0=e.srst_log()[1]
    res='boot ok' if srst0==0 else 'boot resets=%d'%srst0
    rpm='?'
    if na:
        e.crank(2000, cc=(15,), bits=(15,)); e.run(6_040_000)
        rpm='%.0f'%(e.cpu.phys_read16(na)*0.25)
    print('%-18s %-10s nmot@%-6s @2000rpm -> %5s  resets=%d  %s'%(name,res,('%04X'%na) if na else '?',rpm,e.srst_log()[1],ids))
