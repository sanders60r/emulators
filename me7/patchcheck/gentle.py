import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import behave, catalog
def script():
    ph = [('wait', None)]
    pts = [(900, 0x0C0, 0x060), (1200, 0x0E0, 0x080), (1600, 0x120, 0x0A0), (2000, 0x160, 0x0E0), (2500, 0x1A0, 0x140),
           (3000, 0x1E0, 0x180), (3500, 0x220, 0x1C0), (4200, 0x280, 0x240), (5000, 0x2C0, 0x280), (5600, 0x300, 0x2C0),
           (6000, 0x320, 0x300), (5000, 0x200, 0x180), (4000, 0x180, 0x100), (3000, 0x120, 0x0A0), (2000, 0x0E0, 0x080),
           (1400, 0x0C0, 0x060), (900, 0x0B0, 0x060)]
    return ph + [('run', p) for p in pts]
if __name__ == '__main__':
    for sw in sys.argv[1].split(','):
        _, e = behave.record(open(catalog.B(sw), 'rb').read(), script()); r1 = e.srst_reasons()
        _, e = behave.record(open(catalog.B(sw), 'rb').read()); r2 = e.srst_reasons()
        print(sw, 'gentle', len(r1), [x[1] for x in r1][:5], '| default', len(r2), [x[1] for x in r2][:5])
