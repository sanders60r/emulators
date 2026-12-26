"""P010G210 bench for P.md: is ps_w measured or modelled, and how does it compare with the plant?

Same models as enginerun.run (engine.CrankModel / Qadc / Mios, dve.Throttle, air.AirPath, air.Boost)
but built here WITHOUT the immobiliser-state override, WITHOUT the CAN immobiliser flag hold and
WITHOUT any CAN model (no frames fed at all), and nothing else forced. The air model of the program
runs from crank + HFM regardless of injection release, which is all that is needed here.

Phases (rpm@pedal per second, as enginerun profiles):
  A  key-on 1 s (engine stopped): ps_w should equal pu_w (init writers 0xB0AC0 / 0xCF634 / 0xD23B4)
  B  idle / part load / pedal down at 3000-4500 rpm: ps_w, pslm_w, rl_w, pvdkds_w, plant boost
  C  steady 3000 rpm: perturbation of every QADC logical channel 0x00-0x1F (+0.4 V for 0.3 s, back,
     0.3 s settle): which channel moves ps_w? (HFM 0x16 expected; boost 0x1E must not)
Per 0.1 s it records the channels below and the last writer PC of ps_w (cpu.write_map).
    python bench.py [--quick] [--out JSON]"""
import os, sys, json, argparse, struct
ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9)
import boot, me9hw, engine, enginerun, logcheck, dve, air

G = dict(ps_w=(0x7FB954, 2, 0.0390625), pslm_w=(0x7FA91A, 2, 0.0390625), psfglm_w=(0x7FA916, 2, 0.0390625),
         rl_w=(0x7FB958, 2, 0.0234375), mshfm_w=(0x7FB94E, 2, 0.1), pvdkds_w=(0x7FB2B2, 2, 0.0390625),
         pvd_w=(0x7FB2B4, 2, 0.078125), pu_w=(0x803382, 2, 0.0390625), fupsrl_w=(0x803356, 2, 4.57763671875e-06),
         pbrint_w=(0x7FA86A, 2, 0.0390625), psmx_w=(0x7FA878, 2, 0.0390625), nmot_w=(0x7FB44C, 2, 0.25),
         wdkba=(0x804460, 1, 100 / 255.), B_dssv=(0x7FA6EC, 1, 1), ldimx_w=(0x80330E, -2, 0.005),
         ldimn_w=(0x803306, -2, 0.005), lditv_w=(0x803310, -2, 0.005), ldimxak_w=(0x803308, -2, 0.005),
         ldtvm=(0x804422, 1, 100 / 255.), plsol_w=(0x80332E, 2, 0.0390625), gangi=(0x80481E, 1, 1), wped_w=(0x7FB0D8, 2, 0.0015259021896696422))


def rd(b, a, n):
    if n == 1: return b.rd8(a)
    v = b.rd16(a)
    return v - 0x10000 if n < 0 and v & 0x8000 else v


def build(path):
    cpu, regs, b, hw = boot.build(path, core='c')
    flash = open(path, 'rb').read()
    qadc = engine.Qadc(regs, dict(enginerun.IDLE_VOLTS))
    mios = engine.Mios(cpu, regs)
    eng = engine.CrankModel(cpu, regs, hw, rpm=0)
    eng.cams = engine.CamPhasers(b, flash, cpu); eng.ticks.append(eng.cams.tick)
    if not eng.cams.duty_off: eng.cams = None
    eng.ticks.append(dve.Throttle(b, qadc, program='P010G210').tick)
    ap = air.AirPath(b, qadc, cpu, flash, 'P010G210'); eng.ticks.append(ap.tick)
    bo = air.Boost(b, qadc, ap, 'P010G210'); eng.ticks.append(bo.tick)
    can = None
    if os.environ.get('P_PEDALCAN', '1') != '0':
        # only the pedal frame 0x0110483C (second pedal signal + clutch position; byte 0 bit 2 is
        # the reverse-gear signal, left 0 or set by rev[0]); no other CAN frame is sent
        import toucan, canfeed
        can = toucan.CanBus(cpu, regs, hw)
        cl = canfeed.driver_clutch(lambda: eng.rpm)
        canfeed.clutch_switch(regs, cl, cpu)
        base = canfeed.frames(canfeed.load_layout('P010G210'))[canfeed.PEDAL_ID]
        armed = []; step0 = can.step
        def stepper():
            if not armed:
                for m in 'AB':
                    for _, ident, ext, _ in can.m[m].listening():
                        if ident == canfeed.PEDAL_ID:
                            can.add(m, ident, base, 0.02, ext,
                                    fn=lambda t: canfeed.pedal_frame(base, mios.pedal_duty, cl()))
                            armed.append(m)
            step0()
        can.step = stepper; eng.ticks.append(can.step)
    force = {}                                   # QADC channel -> volts, applied after the plant
    eng.ticks.append(lambda: qadc.volts.update(force))
    return cpu, regs, b, hw, qadc, mios, eng, ap, bo, force


def main():
    ap_ = argparse.ArgumentParser(); ap_.add_argument('--quick', action='store_true'); ap_.add_argument('--out')
    a = ap_.parse_args()
    path = dict(enginerun.programs())['P010G210']
    cpu, regs, b, hw, qadc, mios, eng, airp, boost, force = build(path)
    cnt, first, last = cpu.write_map()
    ips = logcheck.idx(G['ps_w'][0])
    rows = []

    def sample(tag, rpm):
        r = dict(t=round(cpu.icount / me9hw.CPU_HZ, 2), tag=tag, rpm_in=rpm, pedal=mios.pedal_duty)
        for n, (ad, sz, k) in G.items(): r[n] = round(rd(b, ad, sz) * k, 3)
        r['ps_w_last_writer'] = '0x%X' % (last[ips] or last[ips + 1])
        r['plant_pvdk_hPa'] = round(boost.target, 1); r['hfm_V'] = round(qadc.volts.get(0x16, 0), 3)
        r['pvdk_V'] = round(qadc.volts.get(0x1E, 0), 3)
        rows.append(r); return r

    def step(rpm, secs, tag, n=10):
        eng.set_rpm(rpm)
        for _ in range(int(secs * n)):
            cpu.run(me9hw.CPU_HZ // n); sample(tag, rpm)

    cpu.run(me9hw.CPU_HZ); r = sample('keyon', 0)
    print('key-on: ps_w %.1f pu_w %.1f pslm_w %.1f B_dssv %d writer %s' % (r['ps_w'], r['pu_w'], r['pslm_w'], r['B_dssv'], r['ps_w_last_writer']))
    prof = [(250, .10), (1200, .10), (800, .10), (800, .10), (800, .10), (2000, .30), (3000, .45), (3000, .60),
            (3000, .98), (3500, .98), (4000, .98), (4500, .98), (4500, .98), (3000, .45)]
    if a.quick: prof = prof[:9]
    for rpm, ped in prof:
        mios.pedal_duty = ped; step(rpm, 1, 'profile %d@%d' % (rpm, ped * 100))
        r = rows[-1]
        print('%-16s nmot %6.0f wdk %5.1f ps %6.1f pslm %6.1f rl %6.1f mshfm %6.1f pvdkds %6.1f pvd %6.1f plant %6.1f pu %6.1f ldimx %6.2f lditv %6.2f w %s' % (
            r['tag'], r['nmot_w'], r['wdkba'], r['ps_w'], r['pslm_w'], r['rl_w'], r['mshfm_w'], r['pvdkds_w'], r['pvd_w'],
            r['plant_pvdk_hPa'], r['pu_w'], r['ldimx_w'], r['lditv_w'], r['ps_w_last_writer']), flush=True)
    # phase C: channel perturbation at steady 3000 rpm, plant outputs frozen (HFM 0x16 and boost
    # 0x1E held at their present voltages, so a channel can only act through the program itself)
    mios.pedal_duty = .45; step(3000, 2, 'settle')
    hold = {0x16: qadc.volts[0x16], 0x1E: qadc.volts[0x1E]}
    force.update(hold); step(3000, 1, 'frozen')
    pert = []
    chans = [0x16, 0x1E, 0x00] if a.quick else list(range(32))
    for ch in chans:
        step(3000, 0.5, 'base %02X' % ch)
        base = [x['ps_w'] for x in rows[-3:]]; bpv = rows[-1]['pvdkds_w']; bml = rows[-1]['mshfm_w']
        v0 = force.get(ch, qadc.volts.get(ch, 0.0)); dv = 0.4 if v0 < 4.5 else -0.4
        force[ch] = v0 + dv
        step(3000, 0.3, 'pert %02X' % ch)
        got = [x['ps_w'] for x in rows[-3:]]; pv = rows[-1]['pvdkds_w']; ml = rows[-1]['mshfm_w']
        if ch in hold: force[ch] = hold[ch]
        else: del force[ch]; qadc.volts[ch] = v0
        step(3000, 0.3, 'back %02X' % ch)
        d = sum(got) / 3 - sum(base) / 3
        pert.append(dict(ch='0x%02X' % ch, v0=round(v0, 3), dv=dv, dps=round(d, 1), dpvdkds=round(pv - bpv, 1), dmshfm=round(ml - bml, 1)))
        print('ch 0x%02X %.2f V %+.1f V: d ps_w %+7.1f hPa  d pvdkds_w %+7.1f  d mshfm_w %+6.1f' % (
            ch, v0, dv, d, pv - bpv, ml - bml), flush=True)
    # phase D: HFM voltage up, boost sensor held: ps_w follows the air mass past pvdkds_w
    sweep = []
    for v in (2.5, 3.0, 3.5, 4.0, 4.5, 4.9):
        force[0x16] = v; step(3000, 1, 'hfm %.1f' % v)
        r = rows[-1]
        sweep.append({k: r[k] for k in ('hfm_V', 'mshfm_w', 'rl_w', 'ps_w', 'pslm_w', 'psmx_w', 'pvdkds_w', 'pvd_w', 'pbrint_w', 'fupsrl_w')})
        print('HFM %.1f V: mshfm %6.1f rl %6.1f ps %6.1f psmx %6.1f pvdkds %6.1f pvd %6.1f  (rl/fupsrl+pbrint %6.1f)' % (
            v, r['mshfm_w'], r['rl_w'], r['ps_w'], r['psmx_w'], r['pvdkds_w'], r['pvd_w'],
            r['rl_w'] / r['fupsrl_w'] + r['pbrint_w'] if r['fupsrl_w'] else 0), flush=True)
    force.clear()
    out = dict(rows=rows, perturbation=pert, hfm_sweep=sweep, resets=['0x%X' % r[0] for r in hw.reset_requests[:4]])
    if a.out:
        json.dump(out, open(a.out, 'w'), indent=0)
    print('resets', out['resets'])


if __name__ == '__main__':
    main()
