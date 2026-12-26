"""Round 5 / B: call the ECU's own lookup code on the bench emulator (C core).

boot(prog)  -> Bench: the program booted for KEYON seconds (no overrides of any kind, no CAN feed),
               then interrupts masked so a direct call runs alone.
Bench.call(pc, regs, ram=..., stop=...) runs from pc with the given registers until the sentinel
return address (LR) or an extra stop PC, and returns the register file at the stop.
Only pure code is called (lookup / interpolation library and the straight-line argument blocks
in front of it); nothing is patched in the image, the bench sources are imported unchanged."""
import os, sys, struct
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import boot, enginerun, me9hw, runprog

SENTINEL = 0x1FFFFC          # calibration area, never executed: a stop point used as return address
SCRATCH = 0x83E000           # CS1 RAM above anything the programs use (used to >= 0x81FFFC)
KEYON = 0.5
EE = 0x8000

PROGS = dict(enginerun.programs())


class Bench:
    def __init__(self, prog, keyon=KEYON):
        self.prog = prog; self.path = PROGS.get(prog, prog)
        self.flash = open(self.path, 'rb').read()
        cpu, regs, b, hw = boot.build(self.path, core='c')
        for x in runprog.valid_markers(b.flash): cpu._flash[x:x + 4] = b'\x5A\x5A\x5A\x5A'
        fh = runprog.fatal_handler(b.flash)
        if fh is not None: cpu.stop_at([fh])
        target = int(keyon * me9hw.CPU_HZ)
        while cpu.icount < target:
            rc = cpu.run(target - cpu.icount)
            if rc == 2: raise RuntimeError('halt at %X' % cpu.pc)
        self.cpu, self.b, self.hw = cpu, b, hw
        self.r2, self.r13 = cpu.r[2], cpu.r[13]
        self.sp = 0x7FE000                        # a stack page well below the task stacks
        cpu.stop_at([SENTINEL])
        # RAM as booted: every call starts from it (lookup hints etc. left by earlier calls are undone);
        # the scratch area above SCRATCH is kept
        self.snap_cal = bytes(b.calram); self.snap_cs1 = bytes(b.cs1[:SCRATCH - 0x800000])

    # memory helpers (RAM is shared with the C core; flash reads come from the image)
    def rd(self, a, n):
        return {1: self.b.rd8, 2: self.b.rd16, 4: self.b.rd32}[n](a)

    def wr(self, a, n, v):
        {1: self.b.wr8, 2: self.b.wr16, 4: self.b.wr32}[n](a, v & ((1 << 8 * n) - 1))

    def wbytes(self, a, data):
        for i, x in enumerate(data): self.b.wr8(a + i, x)

    def call(self, pc, regs=None, ram=(), stops=(), maxn=200000):
        cpu = self.cpu
        self.b.calram[:] = self.snap_cal; self.b.cs1[:SCRATCH - 0x800000] = self.snap_cs1
        for a, n, v in ram: self.wr(a, n, v)
        cpu.r[1] = self.sp; cpu.r[2] = self.r2; cpu.r[13] = self.r13
        for k, v in (regs or {}).items(): cpu.r[k] = v & 0xFFFFFFFF
        cpu.lr = SENTINEL; cpu.pc = pc; cpu.msr = cpu.msr & ~EE
        if stops: cpu.stop_at(list(stops))
        try:
            n0 = cpu.icount
            while True:
                try:
                    rc = cpu.run(maxn)
                except Exception as e:          # an argument block that needs state we did not give
                    raise RuntimeError('run from %X failed: %s' % (pc, e))
                if rc == 2: break
                if cpu.icount - n0 >= maxn: raise RuntimeError('no stop after %d from %X (pc %X)' % (maxn, pc, cpu.pc))
        finally:
            for p in stops: enginerun_clear(cpu, p)
        return dict(pc=cpu.pc, r=list(cpu.r), n=cpu.icount - n0)


def enginerun_clear(cpu, p):
    import ppcfast
    ppcfast.lib().cpu_set_point(cpu.h, p, 1, 0)


def s16(v): return v - 0x10000 if v & 0x8000 else v
def s8(v): return v - 0x100 if v & 0x80 else v
