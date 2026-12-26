"""Checks of sh2.py against the worked examples and special-case tables of the SH-2E software manual.

    python denso/test_sh2_manual.py            the Python core (sh2.py)
    python denso/test_sh2_manual.py --core c   the C core (sh2core.dll via sh2fast.py)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sh2
CORE = sh2.SH2
if '--core' in sys.argv and sys.argv[sys.argv.index('--core') + 1] == 'c':
    import sh2fast; CORE = sh2fast.CSH2

class Ram:
    def __init__(s):
        s.m = bytearray(0x100000); s.flash = s.m; s.ram = bytearray(0xC000)   # flash/ram/_rd/_wr: for the C core
    def _rd(s, a, n): return int.from_bytes(s.m[a & 0xFFFF:(a & 0xFFFF) + n], 'big')
    def _wr(s, a, n, v): s.m[a & 0xFFFF:(a & 0xFFFF) + n] = v.to_bytes(n, 'big')
    def rd8(s, a): return s.m[a & 0xFFFF]
    def rd16(s, a): return int.from_bytes(s.m[a & 0xFFFF:(a & 0xFFFF) + 2], 'big')
    def rd32(s, a): return int.from_bytes(s.m[a & 0xFFFF:(a & 0xFFFF) + 4], 'big')
    def wr8(s, a, v): s.m[a & 0xFFFF] = v & 0xFF
    def wr16(s, a, v): s.m[a & 0xFFFF:(a & 0xFFFF) + 2] = (v & 0xFFFF).to_bytes(2, 'big')
    def wr32(s, a, v): s.m[a & 0xFFFF:(a & 0xFFFF) + 4] = (v & 0xFFFFFFFF).to_bytes(4, 'big')

def run(ops, setup):
    b = Ram(); c = CORE(b)
    for i, o in enumerate(ops): b.wr16(0x1000 + 2 * i, o)
    c.pc = 0x1000; c.r[15] = 0x8000; c.vbr = 0x2000; b.wr32(0x2000 + 13 * 4, 0x3000)
    setup(c, b)
    for _ in ops: c.step()
    return c
fail = 0
def check(name, got, want):
    global fail
    ok = got == want; fail += not ok
    print('%-4s %-46s got %s want %s' % ('ok' if ok else 'FAIL', name, got, want))
H = lambda v: '%08X' % v
P0, N0, PI, NI, ONE, TWO, THREE, NEG2 = 0, 0x80000000, 0x7F800000, 0xFF800000, 0x3F800000, 0x40000000, 0x40400000, 0xC0000000
SNAN = 0x7FC00000          # bit 22 set: signalling on the SH-2E
QN = 0x7FBFFFFF
def fop(op, n, m, fn=None):
    def s(c, b): c.f[2] = m; c.f[3] = n
    return run([0xF000 | 3 << 8 | 2 << 4 | op], s)
# manual examples
check('FADD 3+1 (example)', H(fop(0, ONE, THREE).f[3]), '40800000')
check('FADD -2+3 (example)', H(run([0xF450], lambda c, b: c.f.__setitem__(5, THREE) or c.f.__setitem__(4, NEG2)).f[4]), '3F800000')
# special cases
check('FADD +INF + -INF invalid -> qNaN', H(fop(0, PI, NI).f[3]), H(QN))
check('  ... sets FV and CV', H(fop(0, PI, NI).fpscr & (sh2.FV | sh2.CV)), H(sh2.FV | sh2.CV))
check('FADD +0 + -0 = +0', H(fop(0, P0, N0).f[3]), '00000000')
check('FADD -0 + -0 = -0', H(fop(0, N0, N0).f[3]), '80000000')
check('FSUB -0 - +0 = -0', H(fop(1, N0, P0).f[3]), '80000000')
check('FSUB +0 - +0 = +0', H(fop(1, P0, P0).f[3]), '00000000')
check('FADD sNaN invalid', H(fop(0, SNAN, ONE).fpscr & sh2.FV), H(sh2.FV))
check('FADD qNaN no flag', H(fop(0, QN, ONE).fpscr & sh2.FV), '00000000')
check('FDIV 1/0 -> +INF, FZ', (H(fop(3, ONE, P0).f[3]), bool(fop(3, ONE, P0).fpscr & sh2.FZ)), ('7F800000', True))
check('FDIV 0/0 invalid', H(fop(3, P0, P0).f[3]), H(QN))
check('FDIV INF/INF invalid', H(fop(3, PI, PI).f[3]), H(QN))
check('FDIV 1/-INF = -0', H(fop(3, ONE, NI).f[3]), '80000000')
check('FMUL 0*INF invalid', H(fop(2, P0, PI).f[3]), H(QN))
check('FMUL -0*1 = -0', H(fop(2, N0, ONE).f[3]), '80000000')
check('FMUL overflow -> max finite', H(fop(2, 0x7F000000, 0x7F000000).f[3]), '7F7FFFFF')
check('FMUL underflow -> signed 0', H(fop(2, 0x80800000, 0x00800000).f[3]), '80000000')
check('FDIV 1/3 rounds toward zero', H(fop(3, ONE, THREE).f[3]), '3EAAAAAA')
check('denormal input is zero: 1+denorm', H(fop(0, ONE, 0x00000001).f[3]), H(ONE))
# FCMP
check('FCMP/EQ +0 -0 -> T', fop(4, P0, N0).sr & 1, 1)
check('FCMP/EQ qNaN -> T=0, no V', (fop(4, QN, QN).sr & 1, fop(4, QN, QN).fpscr & sh2.FV), (0, 0))
check('FCMP/GT qNaN -> invalid', H(fop(5, QN, ONE).fpscr & sh2.FV), H(sh2.FV))
check('FCMP/GT 3>1 (FRn>FRm)', fop(5, THREE, ONE).sr & 1, 1)
check('FCMP/GT +INF > +INF -> 0', fop(5, PI, PI).sr & 1, 0)
# enabled exception: destination kept, vector 13, return to next instruction
def en(c, b): c.f[2] = P0; c.f[3] = ONE; c.fpscr |= sh2.EZ
c = run([0xF323], en)
check('EZ set: 1/0 traps to vector 13', (H(c.pc), H(c.f[3]), H(b_ret := c.bus.rd32(c.r[15]))), ('00003000', H(ONE), '00001002'))
# FTRC
def ftrc(x):
    return run([0xF33D], lambda c, b: c.f.__setitem__(3, x))
check('FTRC 2.732 -> 2 (example)', H(ftrc(0x402ED9EB).fpul), '00000002')
check('FTRC -2.5 -> -2', H(ftrc(0xC0200000).fpul), 'FFFFFFFE')
check('FTRC 2^31 out of range -> +MAX, V', (H(ftrc(0x4F000000).fpul), bool(ftrc(0x4F000000).fpscr & sh2.FV)), ('7FFFFFFF', True))
check('FTRC -2^31 fits', H(ftrc(0xCF000000).fpul), '80000000')
check('FTRC -INF -> -MAX, V', (H(ftrc(NI).fpul), bool(ftrc(NI).fpscr & sh2.FV)), ('80000000', True))
check('FTRC qNaN -> -MAX, V', (H(ftrc(QN).fpul), bool(ftrc(QN).fpscr & sh2.FV)), ('80000000', True))
# FNEG / FABS tables
check('FNEG +0 -> -0', H(run([0xF34D], lambda c, b: c.f.__setitem__(3, P0)).f[3]), '80000000')
check('FABS -0 -> +0', H(run([0xF35D], lambda c, b: c.f.__setitem__(3, N0)).f[3]), '00000000')
check('FABS sNaN invalid', bool(run([0xF35D], lambda c, b: c.f.__setitem__(3, SNAN)).fpscr & sh2.FV), True)
# FMAC: two roundings (FR0*FRm, then + FRn)
def fm(c, b): c.f[0] = 0x3F800800; c.f[2] = 0x3F800800; c.f[3] = 0xBF800000   # (1+2^-12)^2 - 1
check('FMAC rounds the product first (not fused)', H(run([0xF32E], fm).f[3]), '3A000000')
# FPSCR fixed bits
check('LDS FPSCR: DN=1, RM=01, rest fixed', H(run([0x436A], lambda c, b: c.r.__setitem__(3, 0xFFFFFFFF)).fpscr), H(sh2.FPSCR_RW | 0x40001))
# MAC.W S=1 saturation, MAC.L S=1 saturation (48-bit)
def mw(c, b):
    c.sr |= 2; c.macl = 0x7FFFFFF0; c.r[1] = 0x100; c.r[2] = 0x104; b.wr16(0x100, 0x7FFF); b.wr16(0x104, 0x7FFF)
c = run([0x412F], mw)
check('MAC.W S=1 saturates MACL', H(c.macl), '7FFFFFFF')
def ml(c, b):
    c.sr |= 2; c.mach = 0x00007FFF; c.macl = 0xFFFFFFF0; c.r[1] = 0x100; c.r[2] = 0x104; b.wr32(0x100, 0x1000); b.wr32(0x104, 0x1000)
c = run([0x012F], ml)
check('MAC.L S=1 saturates at 48 bits', (H(c.mach), H(c.macl)), ('00007FFF', 'FFFFFFFF'))
def ml0(c, b):
    c.r[1] = 0x100; c.r[2] = 0x104; b.wr32(0x100, 0x1234ABCD); b.wr32(0x104, 0x5678EF01)
c = run([0x012F], ml0)
check('MAC.L S=0 signed product', '%08X%08X' % (c.mach, c.macl), '%016X' % (0x1234ABCD * 0x5678EF01))
# PC-relative load in a delay slot: PC = branch destination + 2
def sl(c, b): b.wr32(0x1400, 0x11111111); b.wr32(0x1004, 0x22222222)   # new rule reads 0x1400, old rule 0x1004
c = run([0xA1FE, 0xD100], sl)                   # bra 0x1000+4+0x1FE*2 = 0x1400
check('MOV.L in slot reads from (dest+2)&~3', (H(c.pc), H(c.r[1])), ('00001400', '11111111'))
print('FAILED %d' % fail if fail else 'all passed')
