"""xp20f_ram.py: is the XP RAM block free on 20FWHJ? (Extended Pressure (XP)\\xp_me70_build.py, RAM 0x302F40..)
   python car/xp20f_ram.py [bin] [lo hi]          default: the US T5 stock bin, 0x302F00..0x302F80

Two proofs, as for the 50-series XP RAM (bench\\ramcheck.py there), but over the whole run, boot included:
  1. static: no 4-byte instruction anywhere in the code carries an operand that reaches the block (DPP2 mem form
     0xAF00.. or EXTP/EXTS #0xC0 page offsets), so no stock code addresses it directly;
  2. dynamic: the C core's read watch and RAM write map are on from power-up (before the reset code runs) through key on,
     start, 6 s idle, 2 s at 2000 rpm, a 60 % pedal pull in 3rd to 6300 rpm (bench turbo to 2.0 bar) and a 2 s lift.
     Every read and every write of the block is listed with its pc. After the start a canary (0xA5C3) is written to
     every word; any later stock write would change it."""
import os, sys, ctypes
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from carsim import Car, R
from engine import Engine, Vehicle
import me70

def static_refs(f, lo, hi):
    """4-byte instructions whose 16-bit operand is the block through DPP2 (0xC0 page) or a page-0xC0 EXTP offset"""
    hits = []
    mem = set(range(0x8000 | (lo & 0x3FFF), 0x8000 | (hi & 0x3FFF)))
    off = set(range(lo & 0x3FFF, hi & 0x3FFF))
    for a in range(0x10000, 0x100000 - 4, 2):
        op = f[a]
        v = f[a + 2] | f[a + 3] << 8
        if v in mem and op in (0xF2, 0xF6, 0x02, 0x22, 0x42, 0x04, 0x24, 0x44, 0x64, 0x74, 0x84, 0x94, 0xC2, 0xD2, 0xF3, 0xF7,
                               0x03, 0x23, 0x43, 0x12, 0x32, 0x52, 0x62, 0x72, 0x13, 0x33, 0x53, 0x63, 0x73, 0xE6, 0x26, 0x46, 0x06):
            hits.append(('dpp2', a, f[a:a + 4].hex()))
        if op == 0xD7 and f[a + 2] == 0xC0 and f[a + 3] == 0x00:      # EXTP #00C0, next insn offset
            v2 = f[a + 6] | f[a + 7] << 8
            if v2 in off: hits.append(('extp', a, f[a:a + 8].hex()))
    return hits

def run(f, lo, hi, boost_max=2.0):
    c = Car(f); eng = Engine(c, boost_max=boost_max); veh = Vehicle(c, eng); e = c.e; cpu = e.cpu; L = cpu.L
    L.cpu_watch.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]; L.cpu_watch_n.restype = ctypes.c_uint32; L.cpu_watch_n.argtypes = [ctypes.c_void_p]
    L.cpu_watch_get.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]; L.cpu_watch_get.restype = ctypes.c_uint32
    L.cpu_wmap.argtypes = [ctypes.c_void_p, ctypes.c_int]
    L.cpu_wmap_cnt.argtypes = [ctypes.c_void_p]; L.cpu_wmap_cnt.restype = ctypes.POINTER(ctypes.c_uint8)
    L.cpu_wmap_pc.argtypes = [ctypes.c_void_p]; L.cpu_wmap_pc.restype = ctypes.POINTER(ctypes.c_uint32)
    L.cpu_watch(cpu.h, lo, hi); L.cpu_wmap(cpu.h, 2)
    c.start(900, hook=eng)
    boot_w = [(a, L.cpu_wmap_cnt(cpu.h)[0x10000 + a - 0x300000], hex(L.cpu_wmap_pc(cpu.h)[0x10000 + a - 0x300000]))
              for a in range(lo, hi) if L.cpu_wmap_cnt(cpu.h)[0x10000 + a - 0x300000]]
    boot_r = [(hex(L.cpu_watch_get(cpu.h, i, 0)), hex(L.cpu_watch_get(cpu.h, i, 1))) for i in range(L.cpu_watch_n(cpu.h))]
    L.cpu_wmap(cpu.h, 2); L.cpu_watch(cpu.h, lo, hi)
    for a in range(lo, hi, 2): cpu.phys_write16(a, 0xA5C3)
    L.cpu_wmap(cpu.h, 2)
    c.run(48_000_000, hook=eng)                                      # 6 s idle
    veh.start(2000); c.set_pedal(0.15); c.run(16_000_000, hook=veh)
    c.set_pedal(0.6); peak = 0; n = 0
    while veh.v * veh.k < 6300 and n < 400:
        c.run(600_000, hook=veh); peak = max(peak, eng.pvdk); n += 1
    c.set_pedal(0.0); c.run(16_000_000, hook=veh)
    run_w = [(hex(a), L.cpu_wmap_cnt(cpu.h)[0x10000 + a - 0x300000], hex(L.cpu_wmap_pc(cpu.h)[0x10000 + a - 0x300000]))
             for a in range(lo, hi) if L.cpu_wmap_cnt(cpu.h)[0x10000 + a - 0x300000]]
    run_r = sorted({(hex(L.cpu_watch_get(cpu.h, i, 0)), hex(L.cpu_watch_get(cpu.h, i, 1))) for i in range(L.cpu_watch_n(cpu.h))})
    canary = {hex(a): hex(cpu.phys_read16(a)) for a in range(lo, hi, 2) if cpu.phys_read16(a) != 0xA5C3}
    return dict(boot_writes=len(boot_w), boot_write_pcs=sorted({x[2] for x in boot_w}), boot_reads=boot_r[:20],
                run_writes=run_w, run_reads=run_r[:40], canary_changed=canary, peak_boost=round(peak), rpm=me70.rd(e, 'nmot'),
                resets=[(hex(x), hex(y)) for x, y, z in e.srst_reasons()])

if __name__ == '__main__':
    f = open(sys.argv[1], 'rb').read() if len(sys.argv) > 1 and os.path.exists(sys.argv[1]) else me70.t5()
    lo, hi = (int(sys.argv[-2], 16), int(sys.argv[-1], 16)) if len(sys.argv) > 3 else (0x302F00, 0x302F80)
    print('static refs to 0x%X..0x%X:' % (lo, hi), static_refs(f, lo, hi))
    r = run(f, lo, hi)
    for k, v in r.items(): print(k, v)
