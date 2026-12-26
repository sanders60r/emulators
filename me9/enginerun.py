"""
Run one ME9 program with the engine model (engine.py): key-on, crank, start, idle.

    python me9/enginerun.py BIN PROGRAM [--profile 0/250/1200/800/800/3000/3000/800]
                            [--out DIR] [--channels zwout,zwist,zwbas,msdk_w,te_w] [--lambda [MIX]]

The profile is one engine speed per simulated second (0 = key-on, engine stopped), optionally
with the pedal: 3000@45 is 3000 rpm with a 45 % pedal PWM duty (10 % = released). Sensors are
the key-on / warm idle set IDLE_VOLTS (QADC64 logical channels, from the application's channel
table 0x805890 in P010E500: ub 14 V, coolant 96 C, IAT 23 C, ambient ~1010 hPa, throttle pots
at 2 %, HFM 1.5 V); the pedal PWM is 200 Hz / 10 %.

Program-specific values found by code matching (no addresses per program are hard-coded):
  - immobiliser state byte (r13+X): 'lbz r11,X(r13) / cmpwi r11,5 / bgt / beq / cmpwi r11,2'.
    The CEM challenge over CAN is not modelled, so the state is held at 6 (unlocked) after
    key-on, as car/carsim.py does for the ME7 (B_ECULOCK = 0).
  - CAN immobiliser answer flag (find_can_immo): bits 0x20 / 0x40 held set, otherwise CAN A and B
    drop to diagnostics only 4.5 s after power-on.
  - cam wheel: the application's pattern table (gaps 6 6 24 6 24 24 6 24) must be in the image.
Channel addresses come from each program's logging file (ME9_Logging_Library, logcheck.PROGS).

Writes <PROGRAM>_engine.json in --out: per-second channel values, rpm in vs nmot_w, start
flags, fault-path words that are not 0 / 0x2002 at key-on and at the end, reset requests, and
for each checked channel the RAM write map of the engine phase (writes, distinct values, last
writer PC).
"""
import sys, os, json, struct, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot, me9hw, engine, logcheck

ARCHIVE = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9'
IDLE_VOLTS = {i: 2.5 for i in range(32)}
IDLE_VOLTS.update({0x00: 4.0,          # ambient pressure: ~1010 hPa
                   0x01: 0.85, 0x15: 4.15, 0x18: 2.0,   # throttle pots 1/2, amplified pot 1
                   0x03: 0.6,           # coolant: 96 C
                   0x14: 2.22,          # intake air temperature: 23 C
                   0x16: 1.5,           # HFM
                   0x0F: 1.47,          # ECU box temperature (TX): raw 300 -> 144 on the
                                        # P010E500 curve 0x1D3E20; 2.5 V read 251, above the
                                        # 250 limit, and set SFPTX once the engine ran a while
                   0x17: 2.92,          # battery: 14.0 V
                   0x1E: 1.7})          # pressure upstream of the throttle: ~1056 hPa
# Per-program differences in the channel map (found by giving every logical channel its own
# voltage and reading the program's 10-bit sensor words back). P010BB00 (older hardware) reads
# the ambient pressure sensor on channel 0x01, which is throttle pot 1 in the others; at 0.85 V it
# failed charging pressure, ambient and upstream-throttle pressure paths. Its 5 V supply path
# (0xBA) is a copy of the key-on "group of three" (0xCBC74), so it is not a channel problem.
VOLTS_BY_PROGRAM = {'P010BB00': {0x01: 4.0},
                    # P020G200 (P2): channel 0x17 is the battery here too (0xAA3D8: ub = raw * 0x3C5 / 16,
                    # ub 0x7FABE9; 0.375 V read 1.8 V and kept the pedal module and other checks off).
                    # 0x10's use is not known; 0.75 V as before. The pedal is PWM + CAN (p2can.py).
                    'P020G200': {0x10: 0.75}}
CAM_TABLE = bytes((6, 6, 24, 6, 24, 24, 6, 24))


def find_faults(flash):
    """Fault-path status words (2 bytes per path, numbered from 1) at r13+BASE: BASE is the most
    common X in 'addi r12,r13,X / add r11,r3,r3 / add r12,r12,r11' (the fault report routine,
    P010E500 0x107FFC, and its siblings). The path count is the bound of the loop over them
    (P010E500 0xCFBC4: addi r31,r13,BASE ... cmpwi r29,N)."""
    n = min(len(flash), 0x200000)
    c = collections.Counter()
    for a in range(0, n - 12, 4):
        w0, w1, w2 = struct.unpack_from('>III', flash, a)
        if w0 >> 16 == 0x398D and w1 == 0x7D631A14 and w2 == 0x7D8C5A14: c[w0 & 0xFFFF] += 1
    if not c: return None, None
    d = c.most_common(1)[0][0]
    cnt = collections.Counter()
    for a in range(0, n - 4, 4):
        w = struct.unpack_from('>I', flash, a)[0]
        if w >> 26 == 14 and (w >> 16) & 31 == 13 and w & 0xFFFF == d:
            for k in range(1, 80):
                u = struct.unpack_from('>I', flash, a + 4 * k)[0]
                if u >> 26 == 11 and 0x80 <= u & 0xFFFF < 0xFF: cnt[u & 0xFFFF] += 1; break
    return (d - 0x10000 if d & 0x8000 else d), (cnt.most_common(1)[0][0] if cnt else 0xC8)


def find_immo(flash):
    for a in range(0, min(len(flash), 0x200000) - 20, 4):
        w0, w1, w2, w3, w4 = struct.unpack_from('>IIIII', flash, a)
        if (w0 >> 16) == 0x896D and w1 == 0x2C0B0005 and (w2 >> 16) == 0x4181 \
                and (w3 >> 16) == 0x4182 and w4 == 0x2C0B0002:
            d = w0 & 0xFFFF
            return d - 0x10000 if d & 0x8000 else d
    return None


def find_can_immo(flash):
    """CAN immobiliser check (P010E500 0x11EF48-0x11F33C): from power-on the ECU counts 0.1 s ticks
    (r13-0x4EDF) up to a calibrated limit (0x2D = 4.5 s); unless the CEM's answer matched the
    expected value and its complement (flag byte bits 0x20 and 0x40) by then, it re-arms CAN A and
    B for diagnostics only (0xE553C with the modes 0x1E128C / 0x1E11C4) and stops its periodic
    frames. With the immobiliser coded off it sets both bits itself:
        lbz r12,X(r13) / ori r11,r12,0x60 / stb r11,X(r13)
    Returns X, the flag byte's offset from r13."""
    for a in range(0, min(len(flash), 0x200000) - 12, 4):
        w0, w1, w2 = struct.unpack_from('>III', flash, a)
        if w0 >> 16 == 0x898D and w1 & 0xFFE0FFFF == 0x61800060 and (w2 >> 16) & 0xFC1F == 0x980D \
                and w0 & 0xFFFF == w2 & 0xFFFF:
            d = w0 & 0xFFFF
            return d - 0x10000 if d & 0x8000 else d
    return None


def faults(b, lo, hi):
    out = {}
    for a in range(lo, hi, 2):
        v = b.rd16(a)
        if v not in (0, 0x2002): out['0x%X' % a] = '0x%04X' % v
    return out


def run(path, prog, profile, names, out=None, dumpdir=None, can=None, pedal=None, warmup=None, lambda_=None, warm=None, keep=None):
    """can: None (no CAN model, as before) or fn(toucan.CanBus) that adds the frames to send.
    warmup: None (coolant held at 96 C, as before) or (start C, speedup): warmup.Warmup.
    lambda_: None (UA/UR/rear O2 left at the fixed IDLE_VOLTS, as before) or the plant mixture
    error (e.g. 1.06): lambdasens.LambdaSensors.
    keep: a dict; filled at the end with the battery-backed RAM (CALRAM, CS1) and the serial
    EEPROM, for a warm restart.  warm: such a dict: loaded before reset, so the program starts
    with its RAM kept over the power cycle (no power-fail) and its EEPROM as written."""
    if pedal is None:                              # the CAN pedal feed (ME9_PEDAL=0: off; see canfeed.pedal_frame)
        pedal = (os.environ.get('ME9_PEDAL', '1') != '0' or any(isinstance(x, tuple) for x in profile)) \
            and prog.startswith(('P010', 'P020'))  # P1 pedal frame + clutch pin; P2 0x117 (p2can)
    flash = open(path, 'rb').read()
    cpu, regs, b, hw = boot.build(path, core='c')
    if warm:                                       # battery-backed RAM and EEPROM kept
        b.calram[:] = warm['calram']; b.cs1[:] = warm['cs1']; hw.eeprom.mem[:] = warm['eeprom']
        hw.supply.high = True                      # me9hw.SupplyPin: no power fail
    qadc = engine.Qadc(regs, {**IDLE_VOLTS, **VOLTS_BY_PROGRAM.get(prog, {})})
    mios = engine.Mios(cpu, regs)
    eng = engine.CrankModel(cpu, regs, hw, rpm=0)
    if os.environ.get('ME9_CVVT', '1') != '0':       # engine.CamPhasers: cams follow the VVT outputs
        eng.cams = engine.CamPhasers(b, flash, cpu); eng.ticks.append(eng.cams.tick)
        if not eng.cams.duty_off: eng.cams = None
    if os.environ.get('ME9_THROTTLE', '1') != '0':   # dve.py throttle + air.py HFM (ME9_THROTTLE=0: both off)
        import dve
        eng.ticks.append(dve.Throttle(b, qadc, program=prog).tick)
        if os.environ.get('ME9_AIR', '1') != '0':     # air.py: HFM follows the throttle (ME9_AIR=0: fixed 1.5 V)
            import air
            ap_ = air.AirPath(b, qadc, cpu, flash, prog); eng.ticks.append(ap_.tick)
            if os.environ.get('ME9_BOOST', '1') != '0':   # air.Boost: turbo pressure (ME9_BOOST=0: off)
                eng.ticks.append(air.Boost(b, qadc, ap_, prog).tick)
    wu = None
    if warmup is not None:                         # warmup.py: coolant from a cold start
        import warmup as warmup_
        wu = warmup_.Warmup(b, qadc, cpu, prog, warmup[0], warmup[1],
                            air=locals().get('ap_'))
        wu.rpm_fn = lambda: eng.rpm
        eng.ticks.append(wu.tick)
    ls = None
    if lambda_ is not None:                        # lambdasens.py: LSU via CJ125 + rear narrowband
        import lambdasens
        ls = lambdasens.LambdaSensors(b, qadc, cpu, prog, hw.cj125, mix=lambda_, rpm_fn=lambda: eng.rpm)
        eng.ticks.append(ls.tick)
    bus_can = None
    if can is not None:
        import toucan
        bus_can = toucan.CanBus(cpu, regs, hw)
        if pedal and prog.startswith('P020'):     # p2can: 2nd pedal signal in 0x117
            bus_can.pedal = lambda: mios.pedal_duty
        elif pedal:                                # canfeed: pedal state + 2nd pedal signal, clutch
            import canfeed
            cl = canfeed.driver_clutch(lambda: eng.rpm)
            bus_can.pedal = lambda: mios.pedal_duty; bus_can.clutch = lambda t: cl()
            canfeed.clutch_switch(regs, cl, cpu)
        can(bus_can); eng.ticks.append(bus_can.step)
    import chanmap                               # logging file, or xport votes (no file)
    xmlpath, ch = chanmap.source(prog), chanmap.channels(prog)
    C = {c['name']: c for c in ch}
    watch = ['nmot_w', 'rl_w', 'tmotlin', 'ub', 'ps_w'] + names
    watch = [n for n in dict.fromkeys(watch) if n in C]
    rd = lambda n: (b.rd16 if C[n]['word'] else b.rd8)(C[n]['address'])
    immo = find_immo(flash)
    res = dict(program=prog, image=os.path.relpath(path, ARCHIVE) if path.startswith(ARCHIVE) else path,
               logging_file=os.path.relpath(xmlpath, logcheck.LIB) if xmlpath.startswith(logcheck.LIB) else xmlpath, cam_table=CAM_TABLE in flash,
               immo_state_r13=immo, profile=profile, seconds=[])
    if dumpdir:                                                  # runprog-format maps for logcheck.py
        import ctypes, runprog
        cnt, first, last = cpu.write_map(); rcnt, rlast = cpu.read_map()
    cpu.run(me9hw.CPU_HZ)                                        # key-on, 1 s
    if dumpdir:
        phase_a = tuple(bytes(x) for x in (cnt, first, last))
        for arr in (cnt, first, last): ctypes.memset(arr, 0, ctypes.sizeof(arr))
        snaps = [runprog.dump(b)]
    r13 = cpu.r[13] if hasattr(cpu, 'r') else None
    res['r13'] = '0x%X' % r13 if r13 is not None else None
    fb, nf = find_faults(flash)
    FAULTS = ((r13 + fb + 2) & 0xFFFFFFFF, (r13 + fb + 2 * nf + 2) & 0xFFFFFFFF) if fb is not None else (0, 0)
    res['fault_words'] = ['0x%X' % x for x in FAULTS]
    res['faults_keyon'] = faults(b, *FAULTS)
    if immo is not None and r13 is not None:
        eng.overrides.append(((r13 + immo) & 0xFFFFFFFF, 1, 6))
    # the CEM's immobiliser answer over CAN is not modelled either: hold its "answer matched"
    # bits, as the firmware does itself with the immobiliser coded off
    cimmo = find_can_immo(flash)
    res['can_immo_flag_r13'] = cimmo
    if cimmo is not None and r13 is not None:
        ca = (r13 + cimmo) & 0xFFFFFFFF
        eng.ticks.append(lambda: b.wr8(ca, b.rd8(ca) | 0x60))
    cnt, first, last = cpu.write_map()
    base = {n: rd(n) for n in names if n in C}
    if not dumpdir: snaps = None
    seen = collections.defaultdict(set)
    for k, rpm in enumerate(profile):
        if isinstance(rpm, tuple): rpm, mios.pedal_duty = rpm
        if rpm == 'off':                               # key off: KL15 low, engine stopped (after-run)
            hw.pins.inputs &= ~me9hw.MpioPins.KL15; rpm = 0
        eng.set_rpm(rpm)
        for _ in range(10):
            cpu.run(me9hw.CPU_HZ // 10)
            for n in watch: seen[n].add(rd(n))
        if hw.reset_requests: break
        row = dict(t=round(cpu.icount / me9hw.CPU_HZ, 2), rpm_in=rpm, pedal=mios.pedal_duty)
        row.update({n: rd(n) for n in watch})
        if 'nmot_w' in row: row['rpm_out'] = row['nmot_w'] / 4.0
        if wu is not None:
            row['coolant_model_c'] = round(wu.T, 1); row['coolant_v'] = round(wu.v, 3)
            row['states'] = wu.states()
            for k, v in row['states'].items():
                if v and k not in res.setdefault('warmup_entered', {}): res['warmup_entered'][k] = row['t']
        if ls is not None:
            row['lambda'] = ls.row()
            if row['lambda'].get('B_LRS') and 'closed_loop_at' not in res: res['closed_loop_at'] = row['t']
        row['crank_irqs'] = eng.events
        res['seconds'].append(row)
        if snaps is not None: snaps.append(runprog.dump(b))
    res['faults_end'] = faults(b, *FAULTS)
    if keep is not None:
        keep.update(calram=bytes(b.calram), cs1=bytes(b.cs1), eeprom=bytes(hw.eeprom.mem))
    if bus_can is not None: res['can'] = bus_can.summary().split('\n')
    res['resets'] = ['0x%X at %.3f s' % (r[0], r[2] / me9hw.CPU_HZ) for r in hw.reset_requests[:4]]
    chk = {}
    for n in names:
        if n not in C: chk[n] = 'not in logging file'; continue
        a = C[n]['address']; i = logcheck.idx(a)
        writers = cnt[i] + (cnt[i + 1] if C[n]['word'] else 0)
        lastpc = last[i] or (last[i + 1] if C[n]['word'] else 0)
        chk[n] = dict(address='0x%X' % a, word=C[n]['word'], writes=writers,
                      last_writer='0x%X' % lastpc, distinct=len(seen[n]),
                      values=sorted(seen[n])[:6] + (['...'] if len(seen[n]) > 6 else []),
                      keyon=base.get(n))
    res['channels'] = chk
    if dumpdir:
        os.makedirs(dumpdir, exist_ok=True)
        with open(os.path.join(dumpdir, prog + '_wmap.bin'), 'wb') as f:
            for arr in phase_a: f.write(arr)
            for arr in (cnt, first, last): f.write(bytes(arr))
            for arr in (rcnt, rlast): f.write(bytes(arr))
        with open(os.path.join(dumpdir, prog + '_snaps.bin'), 'wb') as f:
            for x in snaps: f.write(x)
        json.dump(dict(program=prog, bin=path, profile=profile, resets=res['resets'], keyon_s=1.0,
                       engine=True), open(os.path.join(dumpdir, prog + '_status.json'), 'w'), indent=1)
    if out:
        os.makedirs(out, exist_ok=True)
        json.dump(res, open(os.path.join(out, prog + '_engine.json'), 'w'), indent=1)
    return res


def programs():
    """(program, image path) for the eight programs listed in ME9_programs.md, found by file
    name anywhere under the archive folder (it gets reorganised)."""
    import re
    md = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ME9_programs.md')).read()
    where = {}
    for root, ds, fs in os.walk(ARCHIVE):
        for f in fs: where.setdefault(f.lower(), os.path.join(root, f))
    return [(m.group(1), where.get(os.path.basename(m.group(2).strip()).lower()))
            for m in re.finditer(r'^\| (P010\w+) \| ([^|]+?) \|', md, re.M)]


def can_hook(mode, prog):
    if mode == 'quiet': return lambda bus: None
    if mode == 'feed':
        if prog == 'PS50F100':                   # Focus RS: Ford frames (fordcan.py)
            import fordcan
            return fordcan.attach(prog)
        if prog == 'P020G200':                   # 3X25T00: its own receive tables (p2can.py)
            import p2can
            return p2can.attach(prog)
        import canfeed
        return canfeed.attach(prog)
    return None


def _job(args):
    prog, path, prof, names, out, dumpdir, canmode = args
    try:
        r = run(path, prog, prof, names, out, dumpdir, can=can_hook(canmode, prog))
        return prog, None
    except Exception as e:
        return prog, repr(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('bin', help="image, or 'all' for every program in ME9_programs.md")
    ap.add_argument('program', nargs='?')
    ap.add_argument('--profile', default='250/1200/800/800/800/3000/3000/800/800')
    ap.add_argument('--channels', default='zwout,zwist,zwbas,msdk_w,te_w')
    ap.add_argument('--out')
    ap.add_argument('--can', default='none', choices=['none', 'quiet', 'feed'],
                    help='none: no CAN model; quiet: TouCAN model, nothing sent; feed: canfeed.py module frames')
    ap.add_argument('--warmup', help='cold start: START_C[:SPEEDUP] (warmup.py), e.g. -7:20')
    ap.add_argument('--lambda', dest='lam', type=float, nargs='?', const=1.06,
                    help='lambda sensors (lambdasens.py), optional plant mixture error, default 1.06')
    ap.add_argument('--dump', help='also write runprog-format write/read maps and snapshots here (for logcheck.py)')
    a = ap.parse_args()
    prof = [(float(x.split('@')[0]), float(x.split('@')[1]) / 100) if '@' in x else float(x)
            for x in a.profile.split('/')]       # rpm, or rpm@pedal% (PWM duty; 10 = released)
    if a.bin == 'all':
        import multiprocessing
        jobs = [(p, path, prof, a.channels.split(','), a.out, a.dump, a.can) for p, path in programs()]
        with multiprocessing.Pool(len(jobs)) as pool:
            for prog, err in pool.imap_unordered(_job, jobs):
                print(prog, err or 'done', flush=True)
        return
    wu = tuple(float(x) for x in (a.warmup + ':1').split(':')[:2]) if a.warmup else None
    if a.bin == 'all' and wu: sys.exit('--warmup with one program')
    r = run(a.bin, a.program, prof, a.channels.split(','), a.out, a.dump, can=can_hook(a.can, a.program), warmup=wu, lambda_=a.lam)
    for row in r['seconds']: print(row)
    print('faults key-on', r['faults_keyon']); print('faults end', r['faults_end'])
    print('resets', r['resets']); print(json.dumps(r['channels'], indent=1))


if __name__ == '__main__':
    main()
