import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import behave, catalog
for sw in sys.argv[1].split(','):
    f = open(catalog.B(sw), 'rb').read(); out = []
    for ph in (3_300_000, 3_290_000, 3_310_000, 3_320_000):
        _, e = behave.record(f, phase_insn=ph); r = e.srst_reasons(); out.append('%d%s' % (len(r), sorted({'%X' % x[1] for x in r})))
    print(sw, 'stock resets at phase lengths 3.30/3.29/3.31/3.32M:', out, flush=True)
