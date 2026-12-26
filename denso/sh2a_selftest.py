"""Checks of sh2acore.dll's SH-2A instructions on small hand-assembled programs.

Each case puts its code at 0x1000 of a blank flash, sets registers, runs the given number of
instructions and compares registers / memory with the result the SH-2A, SH2A-FPU Software
Manual (REJ09B0051) gives for that instruction. Run: python denso/sh2a_selftest.py
"""
import struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sh2afast
import corecheck

_skip = corecheck.missing()          # degrade to a clean SKIP on a clone without the native core
if _skip:
    print('SKIP (%s)' % _skip); sys.exit(0)

RAM = 0xFFF80000


class Bus:
    def __init__(self):
        self.flash = bytearray(b'\xff' * 0x200000); self.ram = bytearray(0x20000); self.io = {}
    def _rd(self, a, n): return self.io.get((a, n), 0)
    def _wr(self, a, n, v): self.io[(a, n)] = v


def f2u(x): return struct.unpack('>I', struct.pack('>f', x))[0]
def u2f(x): return struct.unpack('>f', struct.pack('>I', x))[0]
def d2u(x): return struct.unpack('>Q', struct.pack('>d', x))[0]


def run(words, n=None, regs=None, setup=None):
    b = Bus(); code = b''.join(struct.pack('>H', w) for w in words)
    b.flash[0x1000:0x1000 + len(code)] = code
    b.flash[0:8] = struct.pack('>II', 0x1000, RAM + 0x8000)
    c = sh2afast.CSH2A(b); c.reset()
    for k, v in (regs or {}).items():
        if k.startswith('r'): c.r[int(k[1:])] = v & 0xFFFFFFFF
        elif k.startswith('fr'): c.f[int(k[2:])] = v
        else: setattr(c, k, v)
    if setup: setup(c, b)
    c.run(n if n is not None else len(words))
    return c, b


fails = []
def check(name, got, want):
    if got != want:
        fails.append(name); print('FAIL %-34s got %s want %s' % (name, hex(got) if isinstance(got, int) else got,
                                                              hex(want) if isinstance(want, int) else want))
    else: print('ok   %s' % name)


# MOVI20 #imm20,Rn: 0000nnnniiii0000 iiii...: sign-extended 20 bits
c, _ = run([0x0180 | 0x0000 | 0x80 >> 0, 0x0000], 1)        # R1, imm bits 19-16 = 8 -> 0x80000 -> negative
check('MOVI20 negative', c.r[1], 0xFFF80000)
c, _ = run([0x0270, 0x1234], 1)
check('MOVI20 positive', c.r[2], 0x71234)
c, _ = run([0x0371, 0x1234], 1)                              # MOVI20S: imm20 << 8
check('MOVI20S', c.r[3], 0x07123400)
c, _ = run([0x03F1, 0xFFFF], 1)
check('MOVI20S negative', c.r[3], 0xFFFFFF00)
check('MOVI20 length 4: pc', run([0x0270, 0x1234], 1)[0].pc, 0x1004)
# MOV.L Rm,@(disp12,Rn) 0011nnnnmmmm0001 0010dddd: disp x4
c, b = run([0x3121, 0x2003], 1, {'r1': RAM, 'r2': 0x11223344})
check('MOV.L Rm,@(disp12,Rn)', struct.unpack('>I', b.ram[12:16])[0], 0x11223344)
c, b = run([0x3121, 0x1005], 1, {'r1': RAM, 'r2': 0xABCD})
check('MOV.W Rm,@(disp12,Rn)', struct.unpack('>H', b.ram[10:12])[0], 0xABCD)
def put(off, data):
    return lambda c, b: b.ram.__setitem__(slice(off, off + len(data)), data)
c, _ = run([0x3121, 0x4007], 1, {'r2': RAM}, put(7, b'\x85'))     # MOV.B @(disp12,Rm),Rn: n=1, m=2
check('MOV.B @(disp12,Rm),Rn sign', c.r[1], 0xFFFFFF85)
c, _ = run([0x3121, 0x8007], 1, {'r2': RAM}, put(7, b'\x85'))
check('MOVU.B @(disp12,Rm),Rn', c.r[1], 0x85)
c, _ = run([0x3121, 0x9002], 1, {'r2': RAM}, put(4, b'\x85\x01'))
check('MOVU.W @(disp12,Rm),Rn', c.r[1], 0x8501)
c, _ = run([0x3121, 0x6001], 1, {'r2': RAM}, put(4, b'\x01\x02\x03\x04'))
check('MOV.L @(disp12,Rm),Rn', c.r[1], 0x01020304)
# bit ops on @(disp12,Rn): 0011nnnn0iii1001 xxxx dddd
c, b = run([0x3139, 0x1002], 1, {'r1': RAM}, put(2, b'\x00'))   # BSET.B #3,@(2,R1)
check('BSET.B #3,@(disp12,Rn)', b.ram[2], 0x08)
c, b = run([0x3139, 0x0002], 1, {'r1': RAM}, put(2, b'\xff'))   # BCLR.B #3
check('BCLR.B #3,@(disp12,Rn)', b.ram[2], 0xF7)
c, _ = run([0x3139, 0x3002], 1, {'r1': RAM, 'sr': 0xF0}, put(2, b'\x08'))   # BLD.B #3 -> T=1
check('BLD.B', c.sr & 1, 1)
c, _ = run([0x3139, 0xB002], 1, {'r1': RAM, 'sr': 0xF0}, put(2, b'\x08'))   # BLDNOT -> T=0
check('BLDNOT.B', c.sr & 1, 0)
c, _ = run([0x3139, 0x4002], 1, {'r1': RAM, 'sr': 0xF1}, put(2, b'\x00'))   # BAND -> 0
check('BAND.B', c.sr & 1, 0)
c, _ = run([0x3139, 0x5002], 1, {'r1': RAM, 'sr': 0xF0}, put(2, b'\x08'))   # BOR -> 1
check('BOR.B', c.sr & 1, 1)
c, _ = run([0x3139, 0x6002], 1, {'r1': RAM, 'sr': 0xF1}, put(2, b'\x08'))   # BXOR 1^1 -> 0
check('BXOR.B', c.sr & 1, 0)
c, _ = run([0x3139, 0xC002], 1, {'r1': RAM, 'sr': 0xF1}, put(2, b'\x00'))   # BANDNOT 1 & !0 -> 1
check('BANDNOT.B', c.sr & 1, 1)
c, _ = run([0x3139, 0xD002], 1, {'r1': RAM, 'sr': 0xF0}, put(2, b'\x08'))   # BORNOT 0 | !1 -> 0
check('BORNOT.B', c.sr & 1, 0)
c, b = run([0x3139, 0x2002], 1, {'r1': RAM, 'sr': 0xF1}, put(2, b'\x00'))   # BST T=1
check('BST.B', b.ram[2], 0x08)
# 16-bit bit ops on Rn: 10000110nnnn1iii BSET, 0iii BCLR; 10000111nnnn0iii BST, 1iii BLD
check('BSET #5,Rn', run([0x863D], 1, {'r3': 0})[0].r[3], 0x20)
check('BCLR #0,Rn', run([0x8630], 1, {'r3': 0xFF})[0].r[3], 0xFE)
check('BST #2,Rn (T=1)', run([0x8732], 1, {'r3': 0, 'sr': 0xF1})[0].r[3], 4)
check('BLD #2,Rn', run([0x873A], 1, {'r3': 4, 'sr': 0xF0})[0].sr & 1, 1)
# MOV.L R0,@Rn+ / MOV.L @-Rm,R0
c, b = run([0x41AB], 1, {'r0': 0xCAFEBABE, 'r1': RAM})
check('MOV.L R0,@Rn+ value', struct.unpack('>I', b.ram[0:4])[0], 0xCAFEBABE); check('MOV.L R0,@Rn+ inc', c.r[1], RAM + 4)
c, _ = run([0x41EB], 1, {'r1': RAM + 4}, put(0, b'\x01\x02\x03\x04'))
check('MOV.L @-Rm,R0 value', c.r[0], 0x01020304); check('MOV.L @-Rm,R0 dec', c.r[1], RAM)
c, _ = run([0x41CB], 1, {'r1': RAM + 1}, put(0, b'\x80'))
check('MOV.B @-Rm,R0 sign', c.r[0], 0xFFFFFF80)
# MOVRT, NOTT
check('MOVRT', run([0x0539], 1, {'sr': 0xF1})[0].r[5], 0)
check('NOTT', run([0x0068], 1, {'sr': 0xF0})[0].sr & 1, 1)
# CLIPS / CLIPU
c, _ = run([0x4191], 1, {'r1': 300, 'sr': 0xF0}); check('CLIPS.B high', c.r[1], 0x7F); check('CLIPS.B CS', (c.sr >> 13) & 1, 1)
check('CLIPS.B low', run([0x4191], 1, {'r1': -300})[0].r[1], 0xFFFFFF80)
check('CLIPS.W in range', run([0x4195], 1, {'r1': -5})[0].r[1], 0xFFFFFFFB)
check('CLIPU.B', run([0x4181], 1, {'r1': 0x1234})[0].r[1], 0xFF)
check('CLIPU.W', run([0x4185], 1, {'r1': 0x12345})[0].r[1], 0xFFFF)
# DIVS / DIVU / MULR
check('DIVS', run([0x4194], 1, {'r0': 7, 'r1': -50})[0].r[1], (-7) & 0xFFFFFFFF)       # toward zero
check('DIVU', run([0x4184], 1, {'r0': 7, 'r1': 50})[0].r[1], 7)
check('MULR', run([0x4180], 1, {'r0': 7, 'r1': 6})[0].r[1], 42)
c, _ = run([0x4184], 1, {'r0': 0, 'r1': 5}, lambda c, b: b.flash.__setitem__(slice(17 * 4, 17 * 4 + 4), struct.pack('>I', 0x2000)))
check('DIVU by zero -> vector 17', c.pc, 0x2000)
# SHAD / SHLD
check('SHAD left', run([0x412C], 1, {'r1': 1, 'r2': 4})[0].r[1], 16)
check('SHAD right arith', run([0x412C], 1, {'r1': -32, 'r2': -3})[0].r[1], (-4) & 0xFFFFFFFF)
check('SHAD right 32', run([0x412C], 1, {'r1': -32, 'r2': -32})[0].r[1], 0xFFFFFFFF)
check('SHLD right', run([0x412D], 1, {'r1': 0x80000000, 'r2': -31})[0].r[1], 1)
check('SHLD right 32', run([0x412D], 1, {'r1': 0x80000000, 'r2': -32})[0].r[1], 0)
# MOVML.L R3,@-R15 then MOVML.L @R15+,R3
c, b = run([0x43F1], 1, {'r0': 10, 'r1': 11, 'r2': 12, 'r3': 13})
check('MOVML push sp', c.r[15], RAM + 0x8000 - 16)
check('MOVML push order (R0 lowest)', struct.unpack('>4I', b.ram[0x8000 - 16:0x8000]), (10, 11, 12, 13))
c, _ = run([0x43F1, 0xE000, 0xE100, 0xE200, 0xE300, 0x43F5], 6, {'r0': 10, 'r1': 11, 'r2': 12, 'r3': 13})
check('MOVML pop', (c.r[0], c.r[1], c.r[2], c.r[3], c.r[15]), (10, 11, 12, 13, RAM + 0x8000))
c, b = run([0x4DF0], 1, {'r13': 1, 'r14': 2, 'pr': 3})                 # MOVMU.L R13,@-R15: PR, R14, R13
check('MOVMU push', struct.unpack('>3I', b.ram[0x8000 - 12:0x8000]), (1, 2, 3))
# JSR/N @Rm (no delay slot), RTS/N, RTV/N
c, _ = run([0x414B], 1, {'r1': 0x1100}); check('JSR/N pc', c.pc, 0x1100); check('JSR/N pr', c.pr, 0x1002)
check('RTS/N', run([0x006B], 1, {'pr': 0x1234})[0].pc, 0x1234)
c, _ = run([0x057B], 1, {'pr': 0x1234, 'r5': 77}); check('RTV/N R0', c.r[0], 77); check('RTV/N pc', c.pc, 0x1234)
c, _ = run([0x8302], 1, {'tbr': RAM}, put(8, struct.pack('>I', 0x1500)))
check('JSR/N @@(disp8,TBR)', (c.pc, c.pr), (0x1500, 0x1002))
check('LDC Rm,TBR / STC TBR,Rn', run([0x414A, 0x024A], 2, {'r1': 0x55AA})[0].r[2], 0x55AA)
# 32-bit instruction in a delay slot: slot illegal (vector 6)
def vec6(c, b): b.flash[24:28] = struct.pack('>I', 0x3000)
check('32-bit in delay slot -> slot illegal', run([0xA000, 0x0270, 0x1234], 2, setup=vec6)[0].pc, 0x3000)
# register banks: interrupt with IBNR.BE = 01 saves R0-R14 etc.; RESBANK restores
def banks(c, b):
    b.flash[0x100 * 4:0x100 * 4 + 4] = struct.pack('>I', 0x1100)
    b.flash[0x1100:0x1104] = struct.pack('>HH', 0xE1FF, 0x005B)     # mov #-1,R1 ; RESBANK
    c.ibnr = 0x4000; c.sr = 0
c, _ = run([0x0009] * 4, 0, {'r1': 0x1111, 'pr': 0x2222}, banks)
c.interrupt(0x100, 5)
check('bank save BN', c.ibnr & 0xF, 1); check('bank save R1', c.s.bank[0][1], 0x1111)
c.run(1); check('handler changes R1', c.r[1], 0xFFFFFFFF)
c.run(1); check('RESBANK R1', c.r[1], 0x1111); check('RESBANK BN', c.ibnr & 0xF, 0); check('RESBANK PR', c.pr, 0x2222)
c, _ = run([0x0009] * 4, 0, {'r1': 0x1111}, banks); c.ibnr = 0x0000; c.interrupt(0x100, 5)
check('no bank when BE = 00', c.ibnr & 0xF, 0)
# FPU: round to nearest (RM = 00) vs toward zero (RM = 01)
one_third_n = f2u(1.0 / 3.0)
c, _ = run([0xF123], 1, {'fr1': f2u(1.0), 'fr2': f2u(3.0), 'fpscr': 0x00040000})       # FDIV FR2,FR1
check('FDIV round to nearest', c.f[1], one_third_n)
c, _ = run([0xF123], 1, {'fr1': f2u(2.0), 'fr2': f2u(3.0), 'fpscr': 0x00040001})
check('FDIV toward zero', c.f[1], f2u(2.0 / 3.0) - (1 if u2f(f2u(2.0 / 3.0)) > 2.0 / 3.0 else 0))
c, _ = run([0xF120], 1, {'fr1': f2u(1.0), 'fr2': 0x00000001, 'fpscr': 0x00040000})     # denormal operand = 0
check('FADD denormal operand is zero', c.f[1], f2u(1.0))
c, _ = run([0xF16D], 1, {'fr1': f2u(2.0), 'fpscr': 0x00040000})
check('FSQRT', c.f[1], f2u(2.0 ** 0.5))
# double precision: FADD DR2,DR0 with PR = 1
def dset(c, b):
    for n, v in ((0, 1.5), (2, 2.25)):
        u = d2u(v); c.f[n] = u >> 32; c.f[n + 1] = u & 0xFFFFFFFF
c, _ = run([0xF020], 1, {'fpscr': 0x000C0000}, dset)
check('FADD DR (PR=1)', (c.f[0] << 32) | c.f[1], d2u(3.75))
c, _ = run([0xF0BD], 1, {'fpscr': 0x000C0000}, dset)                                  # FCNVDS DR0,FPUL
check('FCNVDS', c.fpul, f2u(1.5))
c, _ = run([0xF2AD], 1, {'fpscr': 0x000C0000, 'fpul': f2u(0.1)})                       # FCNVSD FPUL,DR2
check('FCNVSD', (c.f[2] << 32) | c.f[3], d2u(float(u2f(f2u(0.1)))))
c, _ = run([0xF3FD], 1, {'fpscr': 0x00040000}); check('FSCHG', (c.fpscr >> 20) & 1, 1)
c, b = run([0xF12A], 1, {'fpscr': 0x00140000, 'r1': RAM, 'fr2': 0x11111111, 'fr3': 0x22222222})   # FMOV DR2,@R1 (SZ=1)
check('FMOV.D store (SZ=1)', struct.unpack('>2I', b.ram[0:8]), (0x11111111, 0x22222222))
c, _ = run([0x3121, 0x7001], 1, {'r2': RAM}, put(4, struct.pack('>f', 2.5)))          # FMOV.S @(disp12,R2),FR1
check('FMOV.S @(disp12,Rm),FRn', c.f[1], f2u(2.5))

print('%d failed' % len(fails) if fails else 'all passed')
sys.exit(1 if fails else 0)
