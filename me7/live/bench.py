"""Live-tuning bench: run a 50GPHJ bin stock vs with the live-FKKVS shim in the emulator.

STOCK_BIN = the 50GPHJ bin, LIVE_BIN = the same bin with the shim (liveFKKVS v1 era bench)."""
import sys, os, struct, numpy as np
sys.path.insert(0, '/home/claude/me7emu')
import fastemu, behave
STOCK = os.environ['STOCK_BIN']
LIVE = os.environ['LIVE_BIN']
TAB, RAMTAB, FLAG = 0x23558, 0x308010, 0x308008
OUT, TE, NMOT = 0x30297C, 0x302982, 0xF40E

def table(blob):
    nx, ny = struct.unpack_from('<HH', blob, 0)
    xa = struct.unpack_from('<%dH' % nx, blob, 4)
    ya = struct.unpack_from('<%dH' % ny, blob, 4 + 2 * nx)
    cells = struct.unpack_from('<%dH' % (nx * ny), blob, 4 + 2 * nx + 2 * ny)
    return xa, ya, cells

def boot(path):
    f = open(path, 'rb').read()
    e = fastemu.make(f); e.set_ignore_srst(True)
    e.pin_in(*behave.kl15_pin(f))
    for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
    e.run(20_000_000)
    e.crank(250, cc=(15,), bits=(15,)); e.run(3_000_000)
    return f, e

def rd16(e, a): return e.cpu.phys_read16(a)

def sweep(e, pts, per=1_500_000, samples=6, edit=None):
    rows = []
    for i, (rpm, maf, tps) in enumerate(pts):
        e.crank(rpm, cc=(15,), bits=(15,))
        e.adc(0, maf); e.adc(1, tps); e.adc(3, 0x3FF - tps)
        for s in range(samples):
            if edit: edit(e, i, s)
            e.run(per // samples)
            rows.append((rpm, maf, e.cpu.phys_read8(NMOT), rd16(e, TE), rd16(e, OUT)))
    return rows

PTS = [(r, m, t) for r in (900, 1600, 2400, 3200, 4000, 4800, 5600, 6400)
       for m, t in ((0x0C0, 0x060), (0x180, 0x120), (0x260, 0x200), (0x330, 0x300))]

CALL, RET = 0x89A66, 0x89A6A
def run_capture(e, n, log, edit=None):
    """run ~n instructions; every FKKVS lookup appends (x, y, table_ptr, result)."""
    L, h = e.cpu.L, e.cpu.h
    end = e.cpu.icount + n
    while e.cpu.icount < end:
        L.cpu_set_bp(h, CALL)
        if e.run(end - e.cpu.icount) != 3: break
        x, y, p = e.cpu.R(14), e.cpu.R(15), (e.cpu.R(13) << 14 | e.cpu.R(12) & 0x3FFF)
        L.cpu_set_bp(h, RET)
        e.run(1 << 20)
        log.append((x, y, p, e.cpu.R(4), e.cpu.icount))
        if edit: edit(e)
    L.cpu_set_bp(h, 0xFFFFFFFF)

def sweep2(e, pts, per=1_500_000, edit=None):
    log = []
    for rpm, maf, tps in pts:
        e.crank(rpm, cc=(15,), bits=(15,))
        e.adc(0, maf); e.adc(1, tps); e.adc(3, 0x3FF - tps)
        run_capture(e, per, log, edit)
    return log
