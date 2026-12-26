"""Find the 2 MB address of a 1E10 curated channel whose OBD PID or DID handler does not read it
directly (obd2a.py and the DID sentinel test found nothing: the 2 MB handlers answer from a byte or a
copy a task computed earlier).

    python prove2a.py a2|e3|t3 [name ...]     (run from the scratch folder)  -> prove2a_<w>.json

For each channel (spec.SI6, proven on the 1E10 by OBD mode 01 PID xx or DID xxxx):
  1. on the emulated 1E10, three test values held at the channel's address give three different
     answers to the request (want);
  2. on the 2 MB build, every RAM word of the channel's size that the code reads in 300 ms of running
     plus one answer to the request is a candidate (aligned, outside the stacks); for an integer
     channel the 2 MB word is looked for first as a float in physical units (x * factor + offset, and
     that / 100), then in the 1E10's own form;
  3. order: first the words within 16 bytes of channels this script proved before on the build
     (prove2a_<w>.json), then the words found by data flow (read just before a write to a word the handler reads,
     one or two hops), then the rest; within that, the words whose present value gives, by the 1E10's
     answer function (piecewise linear through the three points), the answer the 2 MB build gives now;
     Last, for an OBD PID, the answer's own bytes (1 or 2) as an integer: the byte a task encoded for
     the handler, scaled by the 1E10's three points;
  4. a candidate is the channel when the same three values held there give the same three answers
     as on the 1E10 (each different). Holding is every 0.1 ms before the request and every 0.01 ms
     while it is answered (ecu2a.ask hold=).
The first candidate that passes is taken; the json keeps the search counts. Nothing is written to
flash. The 2 MB build runs key on, then with the engine turning at PROVE_RPM (default 1500, atu3.py
wheel) so the value filter has non-default values; the 1E10 reference runs key on, engine off, as
obd2a.py. Injection, ignition outputs and the immobiliser are not touched.
"""
import sys, os, json, re, struct, collections, time
import spec, ecu2a
from ecu import Ecu
from obd2a import TEST, OVR

DIDX = {'Ssf_Trq_TrqReqTot': (-100.0, 150.0, 400.0), 'Swg_DutyOut': (10.0, 45.0, 80.0),
        'Yon_AirByVlv_On': (0, 1, 2), 'Son_FuelPump_Duty': (20.0, 50.0, 85.0)}
OVR = dict(OVR, **{'Lambda_B1S1': (0.85, 0.95, 1.05), 'O2Current_B1S1': (-0.9, -0.3, 0.3), 'IgnTiming': (-6.0, 12.5, 31.0),
                   'ThrottleRel': (4.0, 39.3, 78.5), 'O2Volt_B1S2': (0.125, 0.5, 0.75),
                   # answers away from a rounding edge: the 2 MB handlers round where the 1E10 truncates
                   'O2Trim_Rear': (0.8, 1.0, 1.15), 'FuelPres': (250.6, 400.6, 550.6)})
MAXTRY, MAXS = int(os.environ.get('PROVE_MAXTRY', 400)), float(os.environ.get('PROVE_MAXS', 900))
OVR_RAW = {'Ssf_Trq_TrqReqTot': (26000, 33000, 40000)}     # raw word values (factor/offset channel)


def channels(only):
    for c in spec.SI6:
        name, a, bits, typ = c[:4]
        if only and name not in only: continue
        m = re.search(r'PID ([0-9A-F]{2})', c[9]); d = re.search(r'DID ([0-9A-F]{4})', c[9])
        if m and 'OBD mode 01' in c[9]: req = [0x01, int(m.group(1), 16)]
        elif d: req = [0x22, int(d.group(1)[:2], 16), int(d.group(1)[2:], 16)]
        else: continue
        vals = OVR_RAW.get(name) or OVR.get(name) or DIDX.get(name) or TEST.get(c[6])
        if vals is None: continue
        yield name, a, bits // 8, typ == 'float', req, vals, c[4], c[5]


def held(e, req, h, pre_ms):
    for _ in range(int(pre_ms * 10)):
        e.run_ms(0.1)
        for x in h: e.put(*x)
    r = e.ask(req, hold=h) or e.ask(req, hold=h)
    return r.hex() if r else None


def varying(want):
    """byte positions of the answer that differ between the three answers"""
    b = [bytes.fromhex(x) for x in want]
    return [i for i in range(min(map(len, b))) if len({x[i] for x in b}) > 1]


def as_int(h, pos):
    b = bytes.fromhex(h); return int.from_bytes(bytes(b[i] for i in pos), 'big') if all(i < len(b) for i in pos) else None


def predict(vals, ys, x):
    p = sorted(zip(vals, ys))
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        if x <= x1 or (x1, y1) == p[-1]:
            return y0 + (y1 - y0) * (x - x0) / ((x1 - x0) or 1)


CAMS = [[0, 30, 180, 210, 360, 390, 540, 570], [90, 120, 270, 300, 450, 480, 630, 660]]
# Cam 1 as the 2 MB program measures it (13A200, 0x2D2AA-0x2D304): at crank events 7 and 15 of its
# angle clock (wheel 96 / 336 / 456 / 696 degrees here) it takes the time since the last cam-1 edge
# as the cam angle (FFF884DC, 0..150 deg) and compares a 3-sample average with it (0xD69DC; FFF88600 vs
# FFF92050, 2 deg). With CAMS the last edge before those events is 66 deg back at one and 126 deg at
# the next, a cam that a real engine cannot give, and the program treats the cam angle as unsteady:
# the A/F heater stays in preheat (FFF92120 / FFF921E4 at 0xD70C8 / 0xD797C). Here the last edge
# sits 66 deg before every one of those events (four teeth per 720 deg, as the calibration's
# CBD_CAMM_CAMNUM). The true profile is still not known; only this property is taken from the code.
CAMS_2A = [[0, 30, 240, 270, 360, 390, 600, 630], CAMS[1]]
RPM = float(os.environ.get('PROVE_RPM', 1500))
# Sensor inputs of an engine running warm (12-bit counts, 5 V full scale), the same on the three 2 MB builds
# (found by sweeping each A/D input and watching the OBD answers, sensors.py): AN0 throttle sensor (PID 45),
# AN6 wideband pump-current voltage (PID 34; ~1840 = 0 mA, lambda 1.0), AN10 wideband reference (PID 34
# current), AN18 coolant (PID 05: 2000 = 33 C, 560 = 90 C; the proofs below ran at 2000), AN21 rear O2
# (PID 15; 500 = 0.61 V), AN23 boost pressure
# (DID D9EE). With all inputs at 0 V the ECU sees open circuits: defaults and fault reactions replace the
# values (lambda 0.7, wastegate 99.99 %), and the value filter below has nothing to go on.
RUN_BOARD = {0: 600, 6: 1840, 10: 2048, 18: 2000, 21: 500, 23: 1700}
BOARD = RUN_BOARD if os.environ.get('PROVE_BOARD', 'run') == 'run' else {}
# the A/D input that moves a channel on the 2 MB builds: words that move with it are tried first
# answer bytes of a channel whose PID carries two values that the 1E10 computes one from the other (PID 34:
# lambda in A-B is made from the current in C-D, so a held current moves both on the 1E10)
FIELD = {'O2Current_B1S1': (4, 6), 'Lambda_B1S1': (2, 4)}
# a PID whose answer also depends on another channel: that channel is held at the same value on both ECUs
# (PID 0A answers fuel pressure minus barometric pressure on the 1E10 and the 2 MB builds alike)
COMPANION = {'FuelPres': ('Scm_AtmoPres_Raw', 100.0)}
LIB = 'D:/Foundation/Denso_Logging_Library'
BUILD = {'a2': '13A200', 'e3': '3E10', 't3': '13T300'}


# the RAM words each channel's OBD / DID handler reads on each 2 MB build (from the handlers' code and a read
# trace of the request): tried before any other candidate, under the same held-value test
HINT = {'13A200': {'Lambda_B1S1': 0xFFF9372C, 'O2Current_B1S1': 0xFFF93718, 'O2Volt_B1S2': 0xFFF8BC3C, 'O2Trim_Rear': 0xFFF8FC20,
                   'ThrottleRel': 0xFFF8BC24, 'FuelPres': 0xFFF8F0C8, 'RunTime': 0xFFF8B99C, 'Swg_DutyOut': 0xFFF92568,
                   'Yon_AirByVlv_On': 0xFFF9128F},
        '3E10': {'Lambda_B1S1': 0xFFF94A44, 'O2Current_B1S1': 0xFFF94A30, 'O2Volt_B1S2': 0xFFF8CF58, 'O2Trim_Rear': 0xFFF90F38,
                 'ThrottleRel': 0xFFF8CF40, 'FuelPres': 0xFFF903E0, 'RunTime': 0xFFF8CCB8, 'Swg_DutyOut': 0xFFF93880,
                 'Yon_AirByVlv_On': 0xFFF925A7},
        '13T300': {'Lambda_B1S1': 0xFFF93824, 'O2Current_B1S1': 0xFFF93810, 'O2Volt_B1S2': 0xFFF8BC6C, 'O2Trim_Rear': 0xFFF8FD0C,
                   'ThrottleRel': 0xFFF8BC54, 'FuelPres': 0xFFF8F1B4, 'RunTime': 0xFFF8B9CC, 'Swg_DutyOut': 0xFFF92660,
                   'Yon_AirByVlv_On': 0xFFF9137B}}


def companion(w, name):
    """([hold on the 1E10], [hold on build w]) for the channel's companion, at its proven addresses"""
    if name not in COMPANION: return [], []
    other, v = COMPANION[name]
    c = next(c for c in spec.SI6 if c[0] == other)
    import csv
    fn = '%s/%s/DENSO_SI6T_%s_Params_evidence.csv' % (LIB, BUILD[w], BUILD[w])
    r = next(r for r in csv.DictReader(open(fn)) if r['name'] == other)
    assert r['type'] == 'float' and c[3] == 'float'
    return [(c[1], 4, v, True)], [(int(r['address'], 16), 4, v, True)]


SENSOR = {'Lambda_B1S1': 6, 'O2Current_B1S1': 6, 'O2Volt_B1S2': 21, 'ThrottleRel': 0, 'Yon_AirByVlv_On': 23}


def boot(w):
    """key on 3 s, then the engine turning at RPM (atu3.py wheel, as lookups_live.py) for 2 s, so that
    load, timing, lambda and the like hold values other than their engine-off defaults (the value filter
    needs them). Injection and ignition outputs are not modelled; nothing here touches the immobiliser."""
    e = ecu2a.Ecu(w); e.car.board.analog.update(BOARD); e.run_ms(3000)
    if RPM:
        g = e.car.chip.bus.engine; g.wheel.set(60, 2, CAMS); g.rpm(RPM); e.run_ms(2000)
    return e


def forms(n, flt, vals, f, o, pos=None, ys=None, req=None):
    """(size, float, values, factor, offset) to look for on the 2 MB build: the 1E10's own form, and for an
    integer channel first a float in physical units (x * factor + offset) and the same / 100; last, for an
    OBD PID, the answer's own bytes (factor / offset from the 1E10's three points)"""
    if not flt and (f, o) != (1, 0):          # the 2 MB builds keep most values as floats: try those first
        ph = tuple(v * f + o for v in vals)
        yield 4, True, ph, 1.0, 0.0
        if max(abs(v) for v in ph) > 2: yield 4, True, tuple(v / 100.0 for v in ph), 100.0, 0.0
    yield n, flt, vals, f, o
    # the OBD answer bytes themselves (an OBD PID only): many 2 MB handlers answer from a byte a task
    # encoded earlier; held at the three answers' own bytes it must give the same three answers
    if req and req[0] == 0x01 and pos and len(pos) in (1, 2) and pos == list(range(pos[0], pos[0] + len(pos))) and len(pos) != n:
        k = (vals[-1] - vals[0]) / float(ys[-1] - ys[0]) if ys[-1] != ys[0] else 0
        if k: yield len(pos), False, tuple(ys), k * f, (vals[0] - k * ys[0]) * f + o


def movers(e, an, n):
    """RAM words of n bytes (aligned) that change when A/D input `an` moves by 600 counts and back"""
    A = e.car.board.analog; old = A.get(an, 0); seen = set()
    for v in (old + 600 if old < 3000 else old - 600, old):
        r0 = bytes(e.car.chip.bus.ram); A[an] = v; e.run_ms(300); r1 = bytes(e.car.chip.bus.ram)
        seen |= {ecu2a.RAM[0] + i for i in range(0, len(r0) - n + 1, n) if r0[i:i + n] != r1[i:i + n]}
    return {a for a in seen if ecu2a.is_var(a)}


def save(w, out):
    fn = 'prove2a_%s.json' % w
    try: old = json.load(open(fn))
    except Exception: old = {}
    old.update(out); json.dump(old, open(fn, 'w'), indent=1)


NEAR = {}


def run(w, only=(), log=print):
    out = {}
    try: NEAR[w] = [int(x['addr'], 16) for x in json.load(open('prove2a_%s.json' % w)).values()]
    except Exception: NEAR[w] = []
    ref = None; k = 0
    e = boot(w)
    for name, a1, n, flt, req, vals, f, o in channels(set(only)):
        ref = Ecu('si6'); ref.run_ms(3000)    # a fresh 1E10 per channel: some held values (the second pedal
        k += 1                                # sensor) leave it no longer answering OBD
        c1, c2 = companion(w, name)
        want = [held(ref, req, [(a1, n, v, flt)] + c1, 300) for v in vals]
        if not all(want):                      # the emulated 1E10 stops answering OBD after a while: start it again
            ref = Ecu('si6'); ref.run_ms(3000)
            want = [held(ref, req, [(a1, n, v, flt)] + c1, 300) for v in vals]
        if not all(want) or len(set(want)) < len(vals):
            log('%-20s %s: no usable answers on 1E10 %s' % (name, bytes(req).hex(), want)); continue
        pos = varying(want)
        if name in FIELD: pos = list(range(*FIELD[name]))   # the channel's own field of the answer
        ys = [as_int(x, pos) for x in want]
        # only the answer bytes this channel moves on the 1E10 are compared (with the request echo and the
        # answer length): the other bytes are other quantities (PID 34: lambda in bytes A-B, current in C-D;
        # PID 15: voltage in A, short-term trim in B), which each ECU has from its own inputs
        sel = lambda h: (h[:4], len(h), tuple(h[2 * i:2 * i + 2] for i in pos)) if h else None
        cur = e.ask(req)
        if not cur or (cur[0] == 0x7F):
            log('%-20s %s: the 2 MB build answers %s' % (name, bytes(req).hex(), cur.hex() if cur else None)); continue
        n0, flt0, vals0, f0, o0 = n, flt, vals, f, o
        got = None; info = []
        F = list(forms(n0, flt0, vals0, f0, o0, pos, ys, req))
        if os.environ.get('PROVE_BYTES_ONLY') and F[-1][0] != n0: F = F[-1:]     # a second pass: the answer bytes only
        for fi, (n, flt, vals, f, o) in enumerate(F):
            if fi: e = boot(w)                     # held values of the last form's candidates may have upset it
            cnt = collections.Counter(); chain = collections.Counter()
            e.cpu.trace_on(ecu2a.RAM[0], ecu2a.RAM[1], cap=1 << 20)
            e.ask(req)
            tr, lost = e.cpu.trace_off(); asktr = tr; basepc = set()
            direct = {t[1] for t in tr if not t[3] and ecu2a.is_var(t[1])}
            cnt.update(t[1] for t in tr if not t[3] and t[2] == n and ecu2a.is_var(t[1]) and (n != 4 or t[1] % 4 == 0)
                       and not (n == 2 and t[1] % 2))
            mid = collections.Counter()
            for part in range(15):               # 300 ms of running, traced in 20 ms parts
                e.cpu.trace_on(ecu2a.RAM[0], ecu2a.RAM[1], cap=1 << 20)
                e.run_ms(20)
                tr, lost = e.cpu.trace_off(); basepc.update(t[0] for t in tr)
                ok = lambda t: not t[3] and t[2] == n and ecu2a.is_var(t[1]) and (n != 4 or t[1] % 4 == 0) and not (n == 2 and t[1] % 2)
                cnt.update(t[1] for t in tr if ok(t))
                # data flow: the reads just before each write to a word the handler read (one hop), and before each write
                # to a word read just before those (two hops), weighted by hop
                for i, t in enumerate(tr):
                    if t[3] and t[1] in direct:
                        for u in tr[max(0, i - 80):i]:
                            if not u[3] and ecu2a.is_var(u[1]) and u[1] not in direct:
                                mid[u[1]] += 1
                                if ok(u): chain[u[1]] += 2
                    elif t[3] and t[1] in mid:
                        for u in tr[max(0, i - 80):i]:
                            if ok(u) and u[1] not in direct: chain[u[1]] += 1
                del tr
            cur = e.ask(req); cy = as_int(cur.hex(), pos) if cur else None
            tol = max(2.0, 0.03 * (max(ys) - min(ys)))
            first, rest = [], []
            order = [a for a, _ in chain.most_common()] + [a for a, _ in cnt.most_common() if a not in chain]
            # the words next to channels already proven on this build come first (the 2 MB code keeps the OBD
            # bytes together as the 1E10 does: CalcLoad is the byte before Throttle on both)
            near = [a for a in sorted({p + d for p in NEAR.get(w, ()) for d in range(-16, 17, n)}) if ecu2a.is_var(a)]
            order = near + [a for a in order if a not in near]
            dr = [a for a in order if a in direct]          # the words the handler itself reads come first
            order = dr + [a for a in order if a not in direct]
            if name in SENSOR:                   # the words that follow the channel's own sensor input come first
                mv = movers(e, SENSOR[name], n)
                order = [a for a in order if a in mv] + sorted(mv - set(order)) + [a for a in order if a not in mv]
            else: mv = set()
            for a2 in order:
                b = e.ram(a2, n)
                x = struct.unpack('>f', b)[0] if flt else int.from_bytes(b, 'big')
                u = int.from_bytes(b, 'big')
                if flt and (ecu2a.RAM[0] <= u < ecu2a.RAM[1] or 0 < u < 0x200000): continue   # a pointer: holding it crashes the code
                if flt and not (x == x and abs(x) < 1e7): rest.append(a2); continue
                py = predict(vals, ys, x)
                (first if cy is not None and py is not None and abs(py - cy) <= tol else rest).append(a2)
            t0 = time.time(); tried = 0; crashed = 0
            seq = first + rest
            seq = [a for a in seq if a in mv] + [a for a in seq if a not in mv]
            # first of all, the words the request's own handler reads (code that ran for the answer and not in
            # 300 ms of running): the variable the answer is made from, rather than a copy upstream of it
            hd = [t[1] for t in asktr if not t[3] and t[0] not in basepc and ok(t)]
            hd = list(dict.fromkeys(hd)); seq = hd + [a for a in seq if a not in hd]
            hint = HINT.get({'a2': '13A200', 'e3': '3E10', 't3': '13T300'}[w], {}).get(name)
            if hint is not None: seq = [hint] + [a for a in seq if a != hint]
            for a2 in seq:
                if tried >= MAXTRY or time.time() - t0 > MAXS: break
                tried += 1
                q = held(e, req, [(a2, n, vals[1], flt)] + c2, 30)
                if sel(q) != sel(want[1]):
                    if q is None or q.startswith('7f') or e.ask(req) is None:   # the held value upset the code: start again
                        crashed += 1; e = boot(w)
                    continue
                ans = [held(e, req, [(a2, n, v, flt)] + c2, 300) for v in vals]
                if list(map(sel, ans)) == list(map(sel, want)): got = a2; got_ans = ans; break
            info.append('%s%d: %d candidates (%d read by the handler, %d by data flow, %d follow the sensor), %d by value, %d tried, %d restarts, %.0f s' % ('f' if flt else 'u', 8 * n, len(order), len(hd), len(chain), len(mv), len(first), tried, crashed, time.time() - t0))
            if got: break
        log('%-20s %s: %s  (%s)' % (name, bytes(req).hex(), '%08X %s%d' % (got, 'float' if flt else 'unsig', 8 * n) if got else 'not found', '; '.join(info)))
        if got: out[name] = {'addr': '%08X' % got, 'req': bytes(req).hex(), 'answers': list(zip(vals, want)), 'answers_here': got_ans,
                             'compared_bytes': pos, 'companion': COMPANION.get(name), 'bits': 8 * n,
                             'type': 'float' if flt else 'unsig', 'factor': f, 'offset': o, 'search': '; '.join(info), 'rpm': RPM}
        save(w, out)
        e = boot(w)                            # a fresh ECU after each channel: no held value lingers
    return out


if __name__ == '__main__':
    w = sys.argv[1]
    out = run(w, sys.argv[2:], log=lambda s: print(s, flush=True))
    save(w, out)
    print('proven', len(out))
