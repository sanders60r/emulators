"""Fast-log patch on every 50-series code build (emulator, 3 Dec 2026).
For one file: (1) stock run: 1 kHz CC27 rate, CAN1 objects 13/14 unused, RAM 0x307300-0x3077FF untouched,
the ECM's own frame rates; (2) patched: 25 channels for 2 s, stock frames unchanged, stop, lease expiry.
    python survey50.py <bin> <emu folder>   -> one JSON line"""
import sys, os, json, collections, types
EMU = sys.argv[2]
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(EMU, 'car'), EMU]
import fastlog_sweep as S
import fastlog_patch as P
S.ARGS = types.SimpleNamespace(bin=sys.argv[1], pids=None)
from carsim import Car

flash = open(sys.argv[1], 'rb').read()
out = dict(file=os.path.basename(sys.argv[1]), build=P.code_build(flash), vector=flash[P.VECTOR:P.VECTOR + 4].hex())

# ---- stock run
c = Car(flash); e = c.e; hz = e.clock_hz()
c.start(900); c.run(int(0.5 * hz))
def ram(): return bytes(e.cpu.phys_read8(a) for a in range(0x307300, 0x307800))
def objs(): return [((e.cpu.phys_read16(0xEF00 + 0x10 * n) >> 6) & 3) == 2 for n in (13, 14)]
seen_ram = bytearray(0x500); obj_used = [False, False]
s0 = e.int_stats().get(0x3B, 0)
from tester import Tester
t = Tester(c, log=lambda *a: None)
rates = collections.Counter(); t0 = e.states
for k in range(20):                       # 1 s idle in 50 ms steps, the ECM's frames counted
    while e.states - t0 < (k + 1) * 0.05 * hz:
        t.tick()
        for tm, i, d in t.answers(): rates[i] += 1
    r = ram(); seen_ram = bytearray(x | (y != 0) for x, y in zip(seen_ram, r))
    obj_used = [a or b for a, b in zip(obj_used, objs())]
cc27 = e.int_stats().get(0x3B, 0) - s0
c.set_pedal(0.4); c.run(int(1.0 * hz)); c.set_pedal(0.0); c.run(int(0.5 * hz))
r = ram(); seen_ram = bytearray(x | (y != 0) for x, y in zip(seen_ram, r)); obj_used = [a or b for a, b in zip(obj_used, objs())]
out.update(cc27_per_s=cc27, obj13_14_used=obj_used, ram_307300_77FF_nonzero=sum(seen_ram),
           stock_resets=e.srst_log()[1], stock_rates={hex(k): v for k, v in sorted(rates.items())})
base = {hex(k): v for k, v in rates.items()}
del c, e, t

# ---- patched
try:
    f2, n = P.patch(flash); out['code_bytes'] = n
    b = S.Bench(); items = b.items(25)
    assert b.start(items, 1)
    b.reset_counts(); b.run(2.0)
    rr = b.check_records(2.0); pr = b.rates(2.0)
    diff = {k: (base.get(k, 0), pr.get(k, 0)) for k in set(base) | set(pr)
            if abs(base.get(k, 0) - pr.get(k, 0)) > 0.15 * max(base.get(k, 0), 5)}
    rr.update(stock_frames_changed=diff, resets=b.resets(), stop_answered=b.stop())
    b.run(0.05); b.reset_counts(); b.run(0.2); rr['frames_after_stop'] = len(b.fl); rr['objects_after'] = sorted(b.objs())
    # lease expiry
    assert b.start(b.items(8), 1, lease=500); t1 = b.e.states / b.hz
    b.reset_counts(); b.run(1.0)
    rr['lease_last_frame_s'] = round(b.fl[-1][0] - t1, 3) if b.fl else None
    rr['magic_after_lease'] = b.e.cpu.phys_read16(0x307400)
    rr['resets_total'] = b.resets()
    ok = (rr['pattern_ok'].split('/')[0] == rr['pattern_ok'].split('/')[1] and rr['records_s'] > 100 and rr['no_gaps'] > 0.98
          and not diff and rr['resets_total'] == 0 and rr['stop_answered'] and rr['frames_after_stop'] == 0
          and rr['lease_last_frame_s'] is not None and 0.4 < rr['lease_last_frame_s'] < 0.65 and rr['magic_after_lease'] == 0
          and 13 not in rr['objects_after'] and 14 not in rr['objects_after'])
    out['patched'] = rr; out['PASS'] = bool(ok and out['cc27_per_s'] > 900 and not any(out['obj13_14_used'])
                                            and out['ram_307300_77FF_nonzero'] == 0)
except Exception as ex:
    import traceback; out['error'] = traceback.format_exc()[-600:]; out['PASS'] = False
print(json.dumps(out, default=str))
