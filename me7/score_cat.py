"""Score the build method on library pairs from catalog.py:  python score_cat.py A:B C:D ..."""
import sys, catalog
from score_pair import score
for p in sys.argv[1:]:
    a,b=p.split(':')
    c=score(catalog.B(a),catalog.X(a)+'_Params.xml',catalog.X(a)+'_PID_RAM.csv',catalog.B(b),catalog.X(b)+'_Params.xml',catalog.X(b)+'_PID_RAM.csv')
    print('%s -> %s correct %d (emulator-only %d) wrong %d disagree %d unresolved %d'%(a,b,c['correct'],c['emulator-only ok'],c['WRONG'],c['disagree (left out)'],c['unresolved']), flush=True)
