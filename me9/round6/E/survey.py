"""Survey KLPRDKVSFL/OH/OL in every ME9 XDF: current parts, image bytes at the record header."""
import sys, os, glob, struct
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import xdfcheck, enginerun
P = dict(enginerun.programs())
NAMES = ('KLPRDKVSFL', 'KLPRDKVSOH', 'KLPRDKVSOL')
def image_for(xdf):
    b = os.path.basename(xdf)
    if 'FOCUS_RS' in b: return xdfcheck.FOCUS_BIN
    v = xdfcheck.BINS.get(b)
    return P.get(v, v) if v else None
for xdf in sorted(glob.glob(os.path.join(xdfcheck.XDFDIR, 'ME9_*.xdf'))):
    imgp = image_for(xdf)
    img = open(imgp, 'rb').read() if imgp else None
    for name, title, kind, info in xdfcheck.xdf_objects(xdf):
        if name not in NAMES or kind != 'XDFTABLE': continue
        s = ' '.join('%s=%X/%d%s/%d' % (k, v['addr'], v['bits'], 's' if v['signed'] else 'u', v['n']) for k, v in sorted(info.items()))
        print(os.path.basename(xdf), name, s)
        if img and 'x' in info:
            a = info['x']['addr']
            print('   hdr-4..:', img[a - 4:a].hex(), '| x..', img[a:a + 8].hex(), '| +8', img[a + 8:a + 16].hex(), '| +16', img[a + 16:a + 48].hex())
