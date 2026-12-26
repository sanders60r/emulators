"""Behavioural RAM fingerprinting: run a bin through a fixed stimulus script and
record every RAM byte after each phase. Two softwares given the same script can
then be matched address-by-address."""
import fastemu        # numpy is imported in record() only: the virtual car needs none of it

def default_script():
    ph = [('wait', None)]
    for ch in range(16):
        for raw in (0x0A0, 0x340):
            ph.append(('adc', (ch, raw)))
        ph.append(('adc', (ch, None)))           # back to baseline
    for rpm, maf, tps in ((800, 0x0C0, 0x060), (1500, 0x120, 0x0A0), (2500, 0x1A0, 0x140),
                          (3500, 0x220, 0x1C0), (5000, 0x2C0, 0x280), (6000, 0x320, 0x300),
                          (2000, 0x100, 0x090), (900, 0x0B0, 0x060)):
        ph.append(('run', (rpm, maf, tps)))
    return ph

BASE = {5: 716, 13: 0x0C0, 1: 0x060, 3: 0x3A0}

def kl15_pin(flash):
    """Ignition-on (KL15) input pin. The firmware's KL15 routine copies the pin
    into two flag bits with two BMOVs a few bytes apart: P2.10 on 40/50-series
    and 20K/N builds (50GPHJ 0x75AD2/6), P4.4 on the 24 MHz builds (20F, 10E*,
    10J0MG, 10R1HJ...). A lone BMOV from either pin elsewhere doesn't count."""
    import re
    def paired(qq, bit):
        hits = [m.start() for m in re.finditer(bytes([0x4A, qq]), flash[:0x100000 - 4])
                if flash[m.start() + 3] >> 4 == bit]
        return any(0 < b - a <= 0x10 for a, b in zip(hits, hits[1:]))
    if paired(0xE4, 4): return ('P4', 1 << 4)
    if paired(0xE0, 10): return ('P2', 1 << 10)
    return ('P2', 1 << 10)

def record(flash, script=None, phase_insn=3_300_000, crank_cc=(15,), crank_bit=(15,)):
    script = script or default_script()
    if len(flash) < 0x100000: flash = flash + b'\xff' * (0x100000 - len(flash))   # 512 KB images (10J0MG, 10R1HJ...)
    e = fastemu.make(flash); e.set_ignore_srst(True)
    import os
    if os.environ.get('ME7_ADWR') == '0': e.cpu.L.cpu_set_adwr(e.cpu.h, 0)
    e.pin_in(*kl15_pin(flash))                    # KL15 ignition on
    for ch in range(16): e.adc(ch, BASE.get(ch, 0x200))
    e.run(20_000_000)
    snaps = []
    cranking = False
    for kind, arg in script:
        if kind == 'adc':
            ch, raw = arg
            e.adc(ch, BASE.get(ch, 0x200) if raw is None else raw)
        elif kind == 'run':
            rpm, maf, tps = arg
            if not cranking:
                e.crank(250, cc=crank_cc, bits=crank_bit); e.run(3_000_000)   # cranking / start
                e.crank(rpm, cc=crank_cc, bits=crank_bit); cranking = True
            else:
                e.crank(rpm, cc=crank_cc, bits=crank_bit)
            e.adc(0, maf); e.adc(1, tps); e.adc(3, 0x3FF - tps)
        e.run(phase_insn)
        snaps.append(bytes(e.cpu.extram[:0x10000]) + bytes(e.cpu.iram[0xE000:0x10000]))
    import numpy as np
    return np.frombuffer(b''.join(snaps), dtype=np.uint8).reshape(len(snaps), -1), e

def addr_to_idx(a):
    if 0x300000 <= a < 0x310000: return a - 0x300000
    if 0xE000 <= a < 0x10000: return 0x10000 + (a - 0xE000)
    return None

def idx_to_addr(i):
    return 0x300000 + i if i < 0x10000 else 0xE000 + (i - 0x10000)
