from paths import ARCHIVE, LIBRARY
import sys, glob, pickle, time
import emu as EM
e = EM.make(open('gphj.bin','rb').read())
t=time.time()
e.run(int(sys.argv[1]) if len(sys.argv)>1 else 15000000)
print("ran %.0fs" % (time.time()-t))
emu_ram = bytes(e.cpu.extram[:0x10000])
open('emu_ram_50gphj.bin','wb').write(emu_ram)
open('emu_iram_50gphj.bin','wb').write(bytes(e.cpu.iram))
D=ARCHIVE+'/RAM Dumps/_Unsorted/'
names=['alexS0r_RAM.bin','R_RAM.bin','Mekanysm_Stock_RAM.bin','05 T5 M66 (Ben)_RAM.bin','February 2nd 2025_RAM.bin','ecu ram.bin','s60r.asis.stg2hilton.11.15.24_RAM.bin']
dumps={n:open(D+n,'rb').read() for n in names}
def agree(a,b,lo=0,hi=0x10000):
    return sum(1 for i in range(lo,hi) if a[i]==b[i])/(hi-lo)
# consensus: bytes identical across all real dumps
real=list(dumps.values())
cons=[i for i in range(0x10000) if all(r[i]==real[0][i] for r in real)]
print("bytes identical in all 7 real dumps:", len(cons))
m=sum(1 for i in cons if emu_ram[i]==real[0][i])
print("emulator matches on those: %d (%.1f%%)" % (m, 100*m/len(cons)))
consnz=[i for i in cons if real[0][i]!=0]
m2=sum(1 for i in consnz if emu_ram[i]==real[0][i])
print("non-zero consensus bytes:", len(consnz), "emu matches %d (%.1f%%)"%(m2,100*m2/max(1,len(consnz))))
for n,d in dumps.items():
    print("%-40s overall agree %.3f" % (n, agree(emu_ram,d)))
