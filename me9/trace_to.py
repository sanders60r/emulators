"""Run the boot to about instruction START, then step until PC == TARGET and print the last
control transfers: trace_to.py TARGET START [N]"""
import sys, collections, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot
target = int(sys.argv[1], 16); start = int(float(sys.argv[2])); n = int(sys.argv[3]) if len(sys.argv) > 3 else 60
cpu, regs, b, hw = boot.build()
cpu.run(start)
hist = collections.deque(maxlen=50000)
for _ in range(5_000_000):
    hist.append((cpu.pc, cpu.r[3])); cpu.step()
    if cpu.pc == target: break
else:
    print('not reached'); sys.exit()
out = []; prev = None; seen = collections.Counter()
for pc, r3 in hist:
    if prev is not None and pc != prev + 4:
        seen[(prev, pc)] += 1
        if seen[(prev, pc)] <= 2: out.append('%X->%X r3=%X' % (prev, pc, r3))
    prev = pc
print('\n'.join(out[-n:]))
print('icount', cpu.icount)
