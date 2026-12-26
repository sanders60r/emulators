"""Run the virtual car on every software in the catalog: does it boot, idle and sweep without
resets, which addresses could not be found, which fault paths are set. One line per software.
    python car/survey.py [--jobs N] [SW ...]   (default: all, one at a time)
--jobs N runs N softwares at once, one emulator per process (12-core PC: about 20); the lines
come out in catalog order, the same as a serial run. Each software's random stream (cam
feedback sampling) is seeded from its name, so a line does not depend on what ran before it."""
import sys, os, time, random; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from engine import Engine
from wot import rd
import faults

def survey(sw):
    t0 = time.time()
    random.seed(sw)
    try:
        f = open(catalog.B(sw), 'rb').read()
    except Exception as ex:
        return '%-10s no bin here' % sw
    miss = []
    try:
        c = Car(f); e = c.e; A = c.A
    except Exception as ex:
        return '%-10s %dkB CAR ERROR %r' % (sw, len(f) // 1024, ex)
    miss = sorted(k for k, v in A.items() if v is None)
    eng = Engine(c)
    try:
        c.start(900, hook=eng); c.run(4_000_000, hook=eng)
        rpm_idle = R(e, A['NMOT_W']) * 0.25 if A.get('NMOT_W') else -1
        c.set_pedal(0.6); e.crank(4000, cc=(15,), bits=(15,)); c.run(6_000_000, hook=eng)
        rl = rd(e, 'rl'); rlsol = rd(e, 'rlsol')
    except Exception as ex:
        import traceback
        tb = traceback.extract_tb(ex.__traceback__)[-2]
        return '%-10s %dkB ERROR %r at %s:%d (missing %s)' % (sw, len(f) // 1024, ex, os.path.basename(tb.filename), tb.lineno,
                                                          ','.join(sorted(k for k, v in A.items() if v is None)))
    res = sorted(set('%05X' % a for a, _, _ in e.srst_reasons()))
    bad = sorted(faults.stored(c, sw))           # fault stored (bit 12)
    pend = sorted(k for k, v in faults.active(c, sw).items() if v[0] not in (0x2002, 0x2000) and k not in bad)
    return '%-10s %4dkB %2dMHz idle %5.0f rpm  4000: rl %5.1f rlsol %5.1f  resets %-14s missing %-30s faults(%d) %s  pending %s  [%ds]' % (
        sw, len(f) // 1024, e.clock_hz() / 1e6, rpm_idle, rl, rlsol, ','.join(res) or '-', ','.join(miss) or '-',
        len(bad), ' '.join(bad[:8]), ' '.join(pend[:6]) or '-', time.time() - t0)

def _job(sw):
    """One software in a worker process: its line plus whatever it printed (addrs notes)."""
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        line = survey(sw)
    return buf.getvalue(), line

if __name__ == '__main__':
    args = sys.argv[1:]; jobs = 1
    if args[:1] == ['--jobs']:
        jobs = int(args[1]); args = args[2:]
    sws = args or list(catalog.BINS)
    if jobs <= 1:
        for sw in sws:
            print(survey(sw), flush=True)
    else:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            for noise, line in ex.map(_job, sws):
                if noise: print(noise, end='')
                print(line, flush=True)
