"""Drive cycle on the virtual car: which running-engine states and readiness monitors does an ME7
software reach? (16 Dec 2026)

A driver model follows a speed trace in gear (Vehicle) with stops at idle (Engine, torque idle).
Every second it samples the software's own flags by PID name (closed loop, adaptations, purge,
heaters, catalyst and rear-O2 control, knock, misfire, readiness), and at the end it asks the ECM
for OBD mode 01 PID 01 (monitor status) over CAN, as a scan tool does (functional 0x18DB33F1,
answer 0x18DAF110).

    python car/drivecycle.py [--jobs N] [--cycle obd|short] [--cold 20] [--inj 1.05] [--osc 0.6]
                             [--canister 40] [--misfire INDEX:RATE] [--json out.json] SW [SW ...]
"""
import sys, os, json, math, random, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# (name, kind, ...) phases. 'idle' s | 'drive' s km/h | 'coast' s (pedal off, in gear) | 'stop' |
# 'wot' s (full throttle, up-shifts at 6000 rpm) | 'fuel' raw (tank level from now on) |
# 'keyoff' s (ignition off, after-run; ends
# the drive); a trailing dict = extras (e.g. knock events)
CYCLES = {
    'short': [('idle', 120), ('drive', 150, 50), ('coast', 10), ('stop',), ('idle', 40)],
    # An OBD-style cycle: start, idle, urban, steady highway, overrun, idle, steady again, idle.
    'obd': [('idle', 120), ('drive', 60, 40), ('drive', 180, 60, {'grade': 0.02}), ('drive', 300, 90), ('coast', 20),
            ('drive', 120, 60, {'grade': 0.02}), ('coast', 15), ('stop',), ('idle', 90), ('drive', 300, 80), ('coast', 20),
            ('stop',), ('idle', 120)],
}
PEDAL_OFF = 0.08         # released pedal: the sensors' rest position (Car default); 0.0 is out of
                         # range low and stores SFPFP1P / SFPFP2P (pedal potentiometers 1 and 2)
GEARS = (120.0, 70.0, 47.0, 36.0, 29.0)     # rpm per km/h, gears 1-5

FLAGS = ['B_LR', 'B_LRA', 'B_LRNRDY', 'B_HSV', 'B_HSVE', 'B_HSHE', 'B_LRHK', 'B_FAKAT', 'B_CDKAT',
         'B_TE', 'B_DTES', 'B_DTEST', 'B_TEVIOL', 'B_TEVNIO', 'B_KR', 'B_KRDWS', 'B_DTP', 'B_LL',
         'B_NWSE', 'B_NWSA', 'B_MDSTOP_M', 'B_MDEIN', 'B_LDRA', 'B_SLS', 'B_DSLS', 'B_MIL', 'B_DMTLMV',
         'B_ATMTPK', 'B_ATMTPA']
VALUES = [('FRA_W', 1 / 32768, 0), ('FRAU_W', 1 / 32768, 0), ('FRAO_W', 1 / 32768, 0), ('RKAT_W', .046875, 1),
          ('FTEAD_W', .001953125, 1), ('TATEOUT', .390625, 0), ('DMLLRI_W', .0030518, 1), ('READY', 1, 0),
          ('FZABGS_W', 1, 0), ('FZABG_W1', 1, 0), ('FZABG_W_2', 1, 0), ('FZABG_W_3', 1, 0), ('FZABG_W_4', 1, 0),
          ('FZABG_W_5', 1, 0), ('LDTVM', .390625, 0), ('USHK', 1, 0), ('WNWSP_W_1', 1, 0)]
SEC = 13_333_333          # instructions per simulated second at ME7_SPI 3


def _rd(e, pid, name, k=1.0, signed=0):
    from carsim import R, B
    v = pid.get(name)
    if v is None: return None
    if isinstance(v, tuple):
        a, b = v
        w = R(e, a & ~1) if a >= 0xF000 else (B(e, a) if b < 8 else R(e, a & ~1))
        if a >= 0xF000 and a & 1 and b < 8: b += 8       # odd byte of the word (B_LRHK 0x30099F.0)
        return (w >> b) & 1
    raw = R(e, v) if name.endswith('_W') else B(e, v)
    if signed and raw >= 32768: raw -= 65536
    return raw * k


def obd_mode01(car, pid=0x01, wait_s=0.3):
    """Ask the ECM mode 01 / pid over the functional OBD id; returns the answer bytes or None."""
    bus = car.bus; was = bus.log_tx; bus.log_tx = True; n0 = len(bus.tx)
    bus.send(0x18DB33F1, bytes([0x02, 0x01, pid, 0, 0, 0, 0, 0]))
    ans = None
    for _ in range(int(wait_s * 20)):
        car.run(SEC // 20)
        for t, i, d in bus.tx[n0:]:
            if i == 0x18DAF110 and len(d) > 2 and d[1] == 0x41 and d[2] == pid:
                ans = bytes(d[:1 + d[0]]); break
        if ans: break
    bus.log_tx = was
    if not was: del bus.tx[n0:]
    return ans


def decode_pid01(a):
    """SAE J1979 PID 01: MIL, DTC count, monitors supported / not complete (spark engine)."""
    if not a or len(a) < 7: return None
    A, B_, C, D = a[3], a[4], a[5], a[6]
    names_bc = ['misfire', 'fuel system', 'components']
    names_cd = ['catalyst', 'heated catalyst', 'evap system', 'secondary air', 'A/C refrigerant',
                'O2 sensor', 'O2 sensor heater', 'EGR']
    mon = {}
    for i, n in enumerate(names_bc):
        if B_ >> i & 1: mon[n] = 'not complete' if B_ >> (i + 4) & 1 else 'complete'
    for i, n in enumerate(names_cd):
        if C >> i & 1: mon[n] = 'not complete' if D >> i & 1 else 'complete'
    return dict(mil=bool(A & 0x80), dtcs=A & 0x7F, monitors=mon)


def kr_addrs(sw):
    """Knock retard per cylinder (dwkrz_0..4) and the mean retard wkrm: not in the PID tables;
    taken from the software's curated logging XML (signed bytes, 0.75 deg)."""
    import glob, re
    import carsim; from paths import LIBRARY as LOGLIB      # carsim puts the repo root on sys.path
    out = {}
    for f in glob.glob(os.path.join(LOGLIB, '*', sw.replace('-', '_'), sw.replace('-', '_') + '_Params.xml')):
        t = open(f, encoding='utf-8', errors='replace').read()
        for m in re.finditer(r'<address>([^<]*)</address>.*?<name>([^<]*)</name>', t, re.S):
            if m.group(2) in ('wkrm', 'dwkrz_0', 'dwkrz_1', 'dwkrz_2', 'dwkrz_3', 'dwkrz_4', 'zwout'):
                out[m.group(2)] = int(m.group(1), 16)
    return out


def drive(sw, cycle='obd', cold=None, inj=1.0, osc=0.3, canister=40.0, misfire=None, log=None):
    from carsim import Car, R, B, catalog
    from engine import Engine, Vehicle
    import addrs, faults
    random.seed(sw)
    f = open(catalog.B(sw), 'rb').read()
    pid = addrs._pid(sw)
    c = Car(f); e = c.e
    eng = Engine(c); veh = Vehicle(c, eng)
    eng.inj = inj; eng.can.g = canister; eng.cat.osc = osc; eng.cat.o2 = osc / 2
    if misfire: eng.misfire = misfire
    if cold is not None: c.cold_start(cold)
    t = 0.0; first = {}; seen = {}; rows = []; phase = 'start'; fault_t = {}
    KR_EXTRA = kr_addrs(sw)

    def sample():
        row = dict(t=round(t, 1), phase=phase, rpm=round(R(e, e.A['NMOT_W']) * 0.25), kmh=round(c.speed, 1),
                   lam=round(eng.lam, 3), tmot=round(c.coolant_c, 1), cat=round(eng.cat.fill(), 3),
                   lamsbg=round(R(e, e.A['LAMSBG_W']) / 4096.0, 4) if e.A.get('LAMSBG_W') else None,
                   purge=round(eng.purge_kgh, 3), can=round(eng.can.g, 1))
        for n in FLAGS:
            v = _rd(e, pid, n)
            if v is None: continue
            row[n] = v
            if v and n not in first: first[n] = (round(t, 1), phase)
        for n, k, s in VALUES:
            v = _rd(e, pid, n, k, s)
            if v is None: continue
            row[n] = round(v, 4)
            seen.setdefault(n, set()).add(round(v, 3))
        for n, a in KR_EXTRA.items():
            if a is not None: row[n] = round(((B(e, a) ^ 0x80) - 0x80) * 0.75, 2)
        row['knocks'] = c.knock.knocks
        for n, (v, d) in faults.active(c, sw).items():
            if v & 0x1000 and n not in fault_t: fault_t[n] = (round(t, 1), phase, '%04x' % v)
        rows.append(row)

    def run(sec, hook, drv=None):
        nonlocal t
        for _ in range(int(sec)):
            if drv: drv()
            c.run(SEC, hook=hook); t += 1; sample()

    c.start(900, hook=eng)
    for ph in (CYCLES[cycle] if isinstance(cycle, str) else cycle):
        kind = ph[0]; phase = kind if kind != 'drive' else 'drive %d' % ph[2]
        # optional last element: a dict of extras for this phase, e.g. {'knock': (0.3, 2.0)}
        # (knock events in the knock IC, see carsim.KnockIC.knock)
        extra = ph[-1] if isinstance(ph[-1], dict) else {}
        veh.grade = extra.get('grade', 0.0)
        c.knock.knock = extra.get('knock'); phase += ' knock' if extra.get('knock') else ''
        if kind == 'idle':
            c.set_pedal(PEDAL_OFF); run(ph[1], eng)
        elif kind == 'stop':
            # brake to a stop: speed down at ~2.5 m/s2 with the pedal off, then idle
            c.set_pedal(PEDAL_OFF)
            while veh.v > 3:          # brakes, not the engine, set the speed: no Vehicle hook here
                veh.v = max(0.0, veh.v - 9.0)
                veh.k = next((k for k in reversed(GEARS) if veh.v * k >= 1100), GEARS[0])
                c.speed = veh.v; c.feed(); e.crank(max(800.0, veh.v * veh.k), cc=(15,), bits=(15,))
                run(1, eng)
            veh.v = 0.0; c.speed = 0.0; c.feed(); e.crank(850, cc=(15,), bits=(15,))
        elif kind == 'wot':
            # full throttle for ph[1] s, shifting up at 6000 rpm (gear 2 from a standstill)
            if veh.v < 3: veh.start(1500); veh.v = 8.0
            veh.k = next((k for k in GEARS if veh.v * k <= 4500), GEARS[-1])
            c.set_pedal(0.6)            # full request (pull.py uses 0.6; 1.0 is out of range: SFPFP1P)
            def shift():
                if veh.v * veh.k > 6000 and veh.k != GEARS[-1]: veh.k = GEARS[GEARS.index(veh.k) + 1]
            run(ph[1], veh, shift)
            c.set_pedal(PEDAL_OFF)
        elif kind == 'fuel':
            # tank level (CEM fuel frame, raw per half, 2005+ builds) from now on; no time passes.
            # A rise while standing is what the ECU takes as refuelling (0x3015E0 .0 / .2 on
            # 50GPHJ), and refuelling is what requests the in-drive evap leak test (DM-TL).
            c.frames.FUEL = int(ph[1])
        elif kind == 'keyoff':
            # ignition off (KL15 pin low, crank stopped) for ph[1] s: the ECU's after-run. Ends
            # the drive: nothing restarts the engine.
            import behave
            port, bit = behave.kl15_pin(f)
            c.set_pedal(PEDAL_OFF); veh.v = 0.0; c.speed = 0.0; c.feed()
            e.pin_in(port, e.pin_in(port) & ~bit); e.crank(0)
            run(ph[1], eng)
        elif kind == 'coast':
            c.set_pedal(PEDAL_OFF); run(ph[1], veh)
        elif kind == 'drive':
            target = ph[2]
            if veh.v < 3: veh.start(1500); veh.v = 8.0; veh.k = GEARS[0]

            # PI driver on the pedal, updated 4 times a second: moderate acceleration (pedal at
            # most 0.45 while far below the target), then holds the speed within ~1 km/h.
            st = dict(i=0.0)
            def driver(target=target, st=st):
                v = veh.v
                # gear by the speed driven, not the target (a launch to 80 km/h in 5th lugged at
                # 600 rpm with the wastegate shut for ~25 s: SFPLDRA on the higher-boost G builds)
                veh.k = next((k for k in reversed(GEARS) if v * k >= 1500), GEARS[0])
                err = target - v
                st['i'] = max(-0.1, min(0.3, st['i'] + 0.0004 * err))
                d = 0.10 + 0.0012 * v + 0.006 * err + st['i']
                c.set_pedal(max(PEDAL_OFF, min(0.45 if err > 8 else 0.7, d)))
            for _ in range(int(ph[1])):
                for q in range(4):
                    driver(); c.run(SEC // 4, hook=veh)
                t += 1; sample()
    a = obd_mode01(c); pid01_src = 'can'
    if a is None:
        # 2003-04 builds have no OBD on CAN (no 18DB33F1 / 18DA10F1 receive object; J1979 is
        # K-line only): PID 01 from RAM, exactly as their own K-line J1979 handler builds it.
        import obdgen
        a = obdgen.pid01(c, f); pid01_src = 'ram (K-line handler)' if a else None
    res = dict(sw=sw, cycle=cycle, seconds=t, resets=len(e.srst_reasons()),
               stored=sorted(faults.stored(c, sw)), stored_at=fault_t,
               pending=sorted(k for k, v in faults.active(c, sw).items() if v[0] not in (0x2002, 0x2000) and not v[0] & 0x1000),
               first=first, values={n: [min(v), max(v)] for n, v in seen.items()},
               pid01=a.hex() if a else None, pid01_decoded=decode_pid01(a), pid01_src=pid01_src,
               status={n: '%04x' % R(e, a) for a, (n, d) in faults.names(sw).items()},
               missing=[n for n in FLAGS + [v[0] for v in VALUES] if n not in pid])
    if log: json.dump(rows, open(log, 'w'))
    return res


def _job(args):
    sw, kw = args
    t0 = time.time()
    try:
        r = drive(sw, **kw)
    except Exception as ex:
        import traceback
        return dict(sw=sw, error=repr(ex), tb=traceback.format_exc()[-800:])
    r['wall_s'] = round(time.time() - t0)
    return r


def summary(r):
    if 'error' in r: return '%-10s ERROR %s' % (r['sw'], r['error'])
    f = r['first']; v = r['values']
    def ft(n): return '%5.0f' % f[n][0] if n in f else '    -'
    def rng(n, fmt='%.3f'): return (fmt + '..' + fmt) % tuple(v[n]) if n in v else '-'
    mon = r['pid01_decoded']['monitors'] if r['pid01_decoded'] else {}
    done = [k for k, s in mon.items() if s == 'complete']
    todo = [k for k, s in mon.items() if s != 'complete']
    return ('%-10s %4.0fs resets %d | LR %s LRA %s HSHE %s LRHK %s FAKAT %s TE %s DTES %s KR %s | FRA %s RKAT %s FTEAD %s '
            '| READY %s | PID01 %s complete: %s; not complete: %s | stored %s pending %s'
            % (r['sw'], r['seconds'], r['resets'], ft('B_LR'), ft('B_LRA'), ft('B_HSHE'), ft('B_LRHK'), ft('B_FAKAT'),
               ft('B_TE'), ft('B_DTES'), ft('B_KR'), rng('FRA_W'), rng('RKAT_W', '%.2f'), rng('FTEAD_W', '%.2f'),
               rng('READY', '%d'), r['pid01'], ','.join(done) or '-', ','.join(todo) or '-',
               ','.join(r['stored']) or '-', ','.join(r['pending']) or '-'))


if __name__ == '__main__':
    import argparse
    from multiprocessing import Pool
    ap = argparse.ArgumentParser()
    ap.add_argument('sw', nargs='+'); ap.add_argument('--jobs', type=int, default=1)
    ap.add_argument('--cycle', default='obd'); ap.add_argument('--cold', type=float)
    ap.add_argument('--inj', type=float, default=1.0); ap.add_argument('--osc', type=float, default=0.3)
    ap.add_argument('--canister', type=float, default=40.0); ap.add_argument('--misfire')
    ap.add_argument('--json'); ap.add_argument('--rows', help='write every sample of the first software here')
    a = ap.parse_args()
    os.environ.setdefault('ME7_SPI', '3')
    mis = None
    if a.misfire:
        cyl, rate = a.misfire.split(':'); mis = (int(cyl), float(rate))
    kw = dict(log=a.rows, cycle=a.cycle, cold=a.cold, inj=a.inj, osc=a.osc, canister=a.canister, misfire=mis)
    out = []
    jobs = [(sw, kw) for sw in a.sw]
    if a.jobs > 1:
        with Pool(min(a.jobs, len(jobs))) as p:
            for r in p.imap(_job, jobs): print(summary(r), flush=True); out.append(r)
    else:
        for j in jobs:
            r = _job(j); print(summary(r), flush=True); out.append(r)
    if a.json: json.dump(out, open(a.json, 'w'), indent=1, default=list)
