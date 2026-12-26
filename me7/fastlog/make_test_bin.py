"""Writes 50GPHJ_fastlog_test.bin (the archive's 23GPPVD0 factory read + the fast-log patch) for the
emulator. Checksums are left as they are; Antler corrects them when it flashes a bin."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import paths, fastlog_patch as P
src = sys.argv[1] if len(sys.argv) > 1 else paths.STOCK + '/50-series/50GPHJ/23GPPVD0 - B5254RT 25RT MAN AWD US/50GPHJ-M66-R-US-Factory.bin'
out = os.path.join(HERE, '50GPHJ_fastlog_test.bin')
f, n = P.patch(open(src, 'rb').read())
open(out, 'wb').write(f)
print('%d bytes of code added -> %s' % (n, out))
