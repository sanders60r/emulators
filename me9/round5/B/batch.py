"""Run prove.py for every XDF with unproven maps / curves and for the applied axis fixes (control),
at most 5 processes at once. Partial CSVs in round5/B/parts."""
import os, sys, subprocess, concurrent.futures as cf
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import xdfcheck
HERE = os.path.dirname(os.path.abspath(__file__)); PARTS = os.path.join(HERE, 'parts'); os.makedirs(PARTS, exist_ok=True)
jobs = []
for xdf, prog in xdfcheck.BINS.items():
    tag = os.path.splitext(xdf)[0]
    jobs.append((prog, xdf, [], os.path.join(PARTS, tag + '_unproven.csv')))
    jobs.append((prog, xdf, ['--fixes'], os.path.join(PARTS, tag + '_control.csv')))
def run(j):
    prog, xdf, extra, out = j
    r = subprocess.run([sys.executable, os.path.join(HERE, 'prove.py'), prog, xdf] + extra + ['--csv', out], capture_output=True, text=True)
    return xdf, extra, r.returncode, (r.stdout + r.stderr)[-3000:]
with cf.ThreadPoolExecutor(5) as ex:
    for xdf, extra, rc, txt in ex.map(run, jobs):
        print('=====', xdf, extra, rc); print(txt)
