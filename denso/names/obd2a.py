"""The 1E10's OBD channels on a 2 MB build (ecu2a): for each OBD mode 01 PID that proves a 1E10
channel (spec.SI6, 'PID xx' in its evidence), the RAM the 2 MB build's PID handler reads (access
trace while it answers) are the candidates; a candidate is the channel when the same three values,
held there on the 2 MB build and at the channel's address on the 1E10, give the same answer on both
and a different answer for each value. -> obd2a_<w>.json  {name: {addr, pid, answers}}

    python obd2a.py a2|e3|t3 [name ...]      (run from the scratch folder)
    python obd2a.py a2 --at FILE_evidence.csv  only the channels in that file, at its addresses
                                             (the DID-carried ones: proves them a second way)"""
import sys, json, re, struct, collections
import spec, ecu2a
from ecu import Ecu

TEST = {'rpm': (800.0, 2500.0, 5200.0), 'g/s': (4.0, 40.0, 160.0), 'kPa': (80.0, 101.0, 150.0), 'C': (-10.0, 35.0, 90.0),
        'deg': (-6.0, 12.5, 31.0), 'lambda': (0.85, 0.95, 1.05), 'mA': (-0.9, 0.5, 1.3), 'V': (0.1, 0.45, 0.85),
        '%': (5.0, 40.0, 90.0), 'g/rev': (0.3, 0.9, 1.6), 'km/h': (10.0, 60.0, 120.0), 's': (100.0, 5000.0, 40000.0)}
OVR = {'CalcLoad': (0x20, 0x80, 0xE0), 'Throttle': (0x10, 0x60, 0xC0), 'Scm_Acc_Pts1': (100, 400, 850),
       'Scm_Acc_Pts2': (100, 400, 850), 'VehicleSpeed': (1500, 6000, 12000), 'RunTime': (100, 5000, 40000),
       'Scm_InManiPres_Raw': (5000, 13000, 26000), 'Scm_InAirTemp_Raw': (30, 70, 120), 'Scm_ClntTemp_Raw': (30, 90, 140),
       'PurgeDuty': (0.1, 0.5, 0.9), 'FuelPres': (150.0, 300.0, 600.0), 'CatTemp': (250.0, 520.0, 810.0),
       'Sfi_LnrAFCmp_bank1': (0.92, 1.0, 1.07), 'Sfi_LnrAFAdp_bank1': (0.92, 1.0, 1.07), 'O2Trim_Rear': (0.92, 1.0, 1.08),
       'Scm_AtmoPres_Raw': (80.0, 95.0, 101.0), 'LambdaTarget': (0.75, 0.9, 1.05), 'ThrottleCmd': (5.0, 40.0, 90.0),
       'Scm_Batt_Volt': (9000, 12500, 14200), 'Scm_BoostPres_Raw': (5000, 13000, 26000)}


def channels():
    for c in spec.SI6:
        m = re.search(r'PID ([0-9A-F]{2})', c[9])
        if not m: continue
        name, a, bits, typ = c[:4]
        vals = OVR.get(name) or TEST.get(c[6])
        if vals is None: continue
        yield name, a, bits // 8, typ == 'float', int(m.group(1), 16), vals


def held(e, pid, h, pre_ms):
    for _ in range(int(pre_ms * 10)):
        e.run_ms(0.1)
        for x in h: e.put(*x)
    r = e.ask([0x01, pid], hold=h) or e.ask([0x01, pid], hold=h)
    return r.hex() if r else None


def main():
    w = sys.argv[1]; only = set(sys.argv[2:]); at = {}
    if sys.argv[2:3] == ['--at']:
        import csv
        at = {r['name']: int(r['address'], 16) for r in csv.DictReader(open(sys.argv[3], encoding='utf-8'))}
        only = set(at)
    ref = Ecu('si6'); ref.run_ms(3000)
    e = ecu2a.Ecu(w); e.run_ms(3000)
    out = {}
    k = 0
    for name, a1, n, flt, pid, vals in channels():
        if only and name not in only: continue
        k += 1
        if k % 4 == 0:                       # the emulated 1E10 stops answering OBD after a while: start it again
            ref = Ecu('si6'); ref.run_ms(3000)
        want = [held(ref, pid, [(a1, n, v, flt)], 300) for v in vals]
        if not all(want) or len(set(want)) < len(vals):
            print('%-20s PID %02X: no usable answers on 1E10 %s' % (name, pid, want), flush=True); continue
        if at:
            ans = [held(e, pid, [(at[name], n, v, flt)], 300) for v in vals]
            ok = ans == want
            print('%-20s PID %02X at %08X: %s' % (name, pid, at[name], 'same answers as 1E10' if ok else 'differs %s / %s' % (ans, want)), flush=True)
            if ok: out[name] = {'addr': '%08X' % at[name], 'pid': '%02X' % pid, 'answers': list(zip(vals, want))}
            continue
        e.cpu.trace_on(ecu2a.RAM[0], ecu2a.RAM[1], cap=1 << 20)
        e.ask([0x01, pid])
        tr, _ = e.cpu.trace_off()
        cnt = collections.Counter(t[1] for t in tr if not t[3] and t[2] == n and ecu2a.is_var(t[1]))
        direct = {t[1] for t in tr if not t[3] and ecu2a.is_var(t[1])}
        cands = [a for a, _ in cnt.most_common(60)]
        if direct and len(cands) < 5:
            # the handler answers from values a task copied earlier: the reads just before each
            # write to one of those, over 200 ms of running, are the candidates too
            e.cpu.trace_on(ecu2a.RAM[0], ecu2a.RAM[1], cap=1 << 22)
            e.run_ms(200)
            tr, _ = e.cpu.trace_off()
            more = collections.Counter()
            for i, t in enumerate(tr):
                if t[3] and t[1] in direct:
                    for u in tr[max(0, i - 120):i]:
                        if not u[3] and u[2] == n and ecu2a.is_var(u[1]) and u[1] not in direct: more[u[1]] += 1
            cands += [a for a, _ in more.most_common(80) if a not in cands]
        got = None
        for a2 in cands:
            if held(e, pid, [(a2, n, vals[1], flt)], 5) != want[1]: continue
            ans = [held(e, pid, [(a2, n, v, flt)], 300) for v in vals]
            if ans == want: got = a2; break
        print('%-20s PID %02X: %s  (%d candidates)' % (name, pid, '%08X' % got if got else 'not found', len(cands)), flush=True)
        if got: out[name] = {'addr': '%08X' % got, 'pid': '%02X' % pid, 'answers': list(zip(vals, want))}
    json.dump(out, open('obd2a_%s%s.json' % (w, '_at' if at else ''), 'w'), indent=1)
    print('proven', len(out))


if __name__ == '__main__':
    main()
