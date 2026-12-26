from paths import ARCHIVE, LIBRARY
import sys, time, collections
import emu as EM
from c167 import CPUHalt
U=ARCHIVE+'/Flash Bins/'
bins={'10ERHJ':U+'10-series/10ERHJ/10ER0000/readout.bin',
 '10J0MG':U+'10-series/10J0MG/C5J0EAA0 - B5234HT MAN 2WD EU/read_P2_250_20261124_132854.bin',
 '20FWHJ':U+'20-series/20FWHJ/52FWIVD0 - B5234HT AUT FWD US/stock flash.bin',
 '40LNHJ':U+'40-series/40LNHJ/ECLNGVD0 - B5254T2 25LT AUT AWD US-BLDC/Factory Readout.bin',
 '40LRHJ':U+'40-series/40LRHJ/ECLRH - B5254T2 25LT AUT AWD US-BLDC/stock file.bin'}
N=int(sys.argv[1])
for name in sys.argv[2:]:
    e=EM.make(open(bins[name],'rb').read())
    t=time.time()
    try:
        e.run(N, profile=True); res='ran'
    except CPUHalt as ex: res=str(ex)
    except Exception as ex: res='EXC '+repr(ex)
    c=e.cpu
    print("%s: %s icount=%d %.0fs R12=%04X R4=%04X R5=%04X" % (name,res,c.icount,time.time()-t,c.R(12),c.R(4),c.R(5)))
    print("   hot:", ' '.join("%06X:%d"%(a,n) for a,n in e.hist.most_common(5)), "ints:", sorted((hex(k),v) for k,v in e.p.stats.items())[:12])
