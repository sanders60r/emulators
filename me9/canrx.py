"""CAN receive tables of ME9 programs with no P1 layout (P020G200 3X25T00, PS50F100 Focus RS):
where each received frame lands in RAM, which signal descriptors point into it, and which code
reads it. Same method as canfeed.discover, but nothing is held: no immobiliser state and no CAN
immobiliser answer (these programs have neither of canfeed's patterns, and none is added here).

  python canrx.py IMAGE PROGRAM [--json OUT]

For every (non-diagnostic) buffer armed after 1.5 s key-on: one tagged frame, the RAM copy found
by its tag; descriptors as canfeed.descriptors; readers from the C core's read map after 1 s of
every frame sent every 20 ms (last reader PC and read count per byte of each copy).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot, me9hw, engine, enginerun, toucan, canfeed

DIAG11 = {0x7DF, 0x7E0}


def bench(path, prog):
    cpu, regs, b, hw = boot.build(path, core='c')
    engine.Qadc(regs, {**enginerun.IDLE_VOLTS, **enginerun.VOLTS_BY_PROGRAM.get(prog, {})})
    engine.Mios(cpu, regs)
    eng = engine.CrankModel(cpu, regs, hw, rpm=0)
    bus = toucan.CanBus(cpu, regs, hw); eng.ticks.append(bus.step)
    return cpu, regs, b, hw, eng, bus


def receive_objects(flash):
    """[(RAM copy, network, length, buffer)] of every 0x1C-byte receive object in the
    calibration-area tables (+0 copy, +4 0, +8 network block, +0x18 length, +0x19 buffer)."""
    import struct
    out = []
    for a in range(0x1C0000, min(len(flash), 0x200000) - 0x1C, 4):
        p, z, net = struct.unpack_from('>III', flash, a)
        ln, mb = flash[a + 0x18], flash[a + 0x19]
        if 0x7F8000 <= p < 0x800000 and z == 0 and 0x7F8000 <= net < 0x800000 and 1 <= ln <= 8 and mb < 16:
            out.append((p, net, ln, mb))
    return sorted(set(out))


def discover(path, prog, keyon=1.5):
    flash = open(path, 'rb').read()
    cpu, regs, b, hw, eng, bus = bench(path, prog)
    rcnt, rlast = cpu.read_map()
    cpu.run(int(keyon * me9hw.CPU_HZ))
    lst = [(m, i, e) for m in 'ABC' for _, i, e, _ in bus.m[m].listening()
           if i not in canfeed.DIAG and not (not e and i in DIAG11)]
    bases = {}
    lo, hi = 0x7F8000, 0x840000
    for n, (m, i, e) in enumerate(lst):
        tag = bytes([0xC3, 0x3C, n, 0xA5, 0x5A, n ^ 0xFF, 0x96, 0x69])
        bus.m[m].inject(i, tag, e)
        cpu.run(me9hw.CPU_HZ // 50)
        k = bytes(b.rd8(a) for a in range(lo, hi)).find(tag)
        if k >= 0: bases[(m, i, e)] = lo + k
    # frames whose copy was not found: the driver checks the length (Ford PS50F100: 0x80 is 7
    # bytes, 0x430 2, 0x4F2 4). Receive objects (+0 RAM copy, +8 network, +0x18 length, +0x19
    # buffer) of the same network as a found copy give the length and the copy address.
    objs = receive_objects(flash)
    mbs = {(m, i, e): k for m in 'ABC' for k, i, e, _ in bus.m[m].listening()}
    dlc = {}
    for key, base in bases.items():
        for o in objs:
            if o[0] == base and o[3] == mbs[key]: dlc[key] = o[2]
    nets = {o[1] for o in objs if o[0] in bases.values()}
    for n, key in enumerate(lst):
        if key in bases: continue
        for ptr, net, ln, mb in objs:
            if net in nets and mb == mbs[key] and ptr not in bases.values():
                tag = bytes([0xC3, 0x3C, n, 0xA5, 0x5A, n ^ 0xFF, 0x96, 0x69])[:ln]
                bus.m[key[0]].inject(key[1], tag, key[2])
                cpu.run(me9hw.CPU_HZ // 50)
                if bytes(b.rd8(ptr + j) for j in range(ln)) == tag:
                    bases[key] = ptr; dlc[key] = ln; break
    descs = canfeed.descriptors(flash, bases)
    # readers: every frame (a fixed, non-zero pattern) every 20 ms for 1 s
    import ctypes
    for arr in (rcnt, rlast): ctypes.memset(arr, 0, ctypes.sizeof(arr))
    for m, i, e in lst: bus.add(m, i, bytes([0x5A] * dlc.get((m, i, e), 8)), 0.02, e)
    cpu.run(me9hw.CPU_HZ)
    import logcheck
    out = {}
    for (m, i, e) in lst:
        base = bases.get((m, i, e))
        ent = dict(module=m, ext=bool(e), ram='0x%X' % base if base else None, dlc=dlc.get((m, i, e), 8),
                   signals=[], readers=[])
        if base:
            ent['signals'] = [[p0 - base, mask, shift, size, p1 - base, ubm]
                              for s0, p0, p1, mask, shift, ubm, size in descs if s0 == base]
            for j in range(8):
                x = logcheck.idx(base + j)
                ent['readers'].append(['0x%X' % rlast[x] if rcnt[x] else None, rcnt[x]])
        out['0x%X' % i] = ent
    return out, bus.summary()


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument('image'); ap.add_argument('program'); ap.add_argument('--json')
    a = ap.parse_args()
    lay, summ = discover(a.image, a.program)
    print(summ)
    for k, v in lay.items():
        print(k, v['module'], v['ram'], 'signals', len(v['signals']), 'readers', ' '.join('%s/%d' % (r[0], r[1]) for r in v['readers']))
    if a.json:
        old = json.load(open(a.json)) if os.path.exists(a.json) else {}
        old[a.program] = lay
        json.dump(old, open(a.json, 'w'), indent=1)
