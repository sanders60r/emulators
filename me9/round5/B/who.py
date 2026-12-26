"""Which code reads each disputed XDF map/curve (from the existing fmap pickles in %TEMP%/me9probe)."""
import sys, os, csv, pickle, array, collections
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import xdfcheck
XDF = sys.argv[1]; PROG = sys.argv[2]
C, P, L = [array.array('I', b) for b in pickle.load(open(os.path.join(os.environ['TEMP'], 'me9probe', 'fmap_%s.pkl' % PROG), 'rb'))]
rows = list(csv.DictReader(open(r'D:\Foundation\emulators\me9\out\xdf_conversions_2026-12-17.csv')))
want = {r['name'] for r in rows if r['xdf'] == XDF and r['verdict'] == 'unproven' and r['type'] != 'VALUE'}
if len(sys.argv) > 3: want = set(sys.argv[3].split(','))
for name, title, kind, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, XDF)):
    if name not in want: continue
    print(name, kind)
    for k, p in sorted(info.items()):
        a = p['addr']; n = p['n'] * p['bits'] // 8
        h = collections.Counter((P[i], L[i]) for i in range(a, a + n) if C[i])
        print('  %s addr %X n %d bits %d signed %d eq %s  read %d/%d  by %s' % (k, a, p['n'], p['bits'], p['signed'], p['eq'], sum(1 for i in range(a, a+n) if C[i]), n,
              ' '.join('%X<%X' % kk for kk, _ in h.most_common(4))))
        print('     hdr before: cnt %s' % (' '.join('%X:%d' % (i, C[i]) for i in range(a - 4, a))))
