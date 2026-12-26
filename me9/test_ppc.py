"""Instruction-semantics tests for me9/ppc.py (run: python me9/test_ppc.py)."""
import os, sys, math, struct, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ppc
from ppc import PPC, CA, OV, SO, bits_d, d_bits


class RamBus:
    """64 KB of RAM at 0; code is written at 0x1000."""
    def __init__(self): self.m = bytearray(0x10000)
    def cacheable(self, pc): return False
    def fetch(self, a): return self.rd32(a)
    def rd32(self, a): return struct.unpack_from('>I', self.m, a)[0]
    def rd16(self, a): return struct.unpack_from('>H', self.m, a)[0]
    def rd8(self, a): return self.m[a]
    def wr32(self, a, v): struct.pack_into('>I', self.m, a, v)
    def wr16(self, a, v): struct.pack_into('>H', self.m, a, v)
    def wr8(self, a, v): self.m[a] = v


def cpu_with(*words):
    b = RamBus(); c = PPC(b); c.msr = ppc.FP
    for i, w in enumerate(words): b.wr32(0x1000 + 4 * i, w)
    c.pc = 0x1000
    return c


def run(c, n):
    for _ in range(n): c.step()


def D(op, rd, ra, simm): return (op << 26) | (rd << 21) | (ra << 16) | (simm & 0xFFFF)
def X(xo, rd, ra, rb, rc=0, op=31): return (op << 26) | (rd << 21) | (ra << 16) | (rb << 11) | (xo << 1) | rc
def XO(xo, rd, ra, rb, oe=0, rc=0): return X(xo | (0x200 if oe else 0), rd, ra, rb, rc)
def M(op, rs, ra, sh, mb, me, rc=0): return (op << 26) | (rs << 21) | (ra << 16) | (sh << 11) | (mb << 6) | (me << 1) | rc
def A(xo, frt, fra, frb, frc=0, op=63, rc=0): return (op << 26) | (frt << 21) | (fra << 16) | (frb << 11) | (frc << 6) | (xo << 1) | rc


class Rotate(unittest.TestCase):
    def test_rlwinm_clrlwi_slwi(self):
        c = cpu_with(M(21, 3, 4, 0, 28, 31), M(21, 3, 5, 4, 0, 27), M(21, 3, 6, 30, 2, 31))
        c.r[3] = 0x12345678
        run(c, 3)
        self.assertEqual(c.r[4], 0x8)              # clrlwi r4,r3,28
        self.assertEqual(c.r[5], 0x23456780)       # slwi r5,r3,4
        self.assertEqual(c.r[6], 0x048D159E)       # srwi r6,r3,2

    def test_rlwinm_wrapped_mask(self):
        # rlwinm r4,r3,0,31,29 (mb > me): clears bit 30 only
        c = cpu_with(M(21, 3, 4, 0, 31, 29)); c.r[3] = M32 = 0xFFFFFFFF
        run(c, 1); self.assertEqual(c.r[4], 0xFFFFFFFD)

    def test_rlwimi(self):
        # rlwimi r4,r3,8,16,23: insert byte 0 of r3 into bits 16-23 of r4
        c = cpu_with(M(20, 3, 4, 8, 16, 23)); c.r[3] = 0x000000AB; c.r[4] = 0x11223344
        run(c, 1); self.assertEqual(c.r[4], 0x1122AB44)

    def test_record_sets_cr0(self):
        c = cpu_with(M(21, 3, 4, 0, 0, 0, rc=1)); c.r[3] = 0x80000000
        run(c, 1); self.assertEqual(c.cr >> 28, 8)


class Carry(unittest.TestCase):
    def test_addc_adde(self):
        c = cpu_with(XO(10, 5, 3, 4), XO(138, 6, 7, 8))
        c.r[3], c.r[4], c.r[7], c.r[8] = 0xFFFFFFFF, 2, 1, 1
        run(c, 1); self.assertEqual((c.r[5], bool(c.xer & CA)), (1, True))
        run(c, 1); self.assertEqual((c.r[6], bool(c.xer & CA)), (3, False))

    def test_subfc_borrow(self):
        c = cpu_with(XO(8, 5, 3, 4)); c.r[3], c.r[4] = 5, 3       # 3 - 5
        run(c, 1); self.assertEqual(c.r[5], 0xFFFFFFFE); self.assertFalse(c.xer & CA)
        c = cpu_with(XO(8, 5, 3, 4)); c.r[3], c.r[4] = 3, 5       # 5 - 3
        run(c, 1); self.assertEqual(c.r[5], 2); self.assertTrue(c.xer & CA)

    def test_subfe_addze_64bit(self):
        # 64-bit subtract 0x00000001_00000000 - 1 = 0x00000000_FFFFFFFF
        c = cpu_with(XO(8, 9, 5, 3), XO(136, 10, 6, 4))           # subfc lo; subfe hi
        c.r[3], c.r[4] = 0, 1                                     # a = hi 1, lo 0
        c.r[5], c.r[6] = 1, 0                                     # b = hi 0, lo 1
        run(c, 2); self.assertEqual((c.r[10], c.r[9]), (0, 0xFFFFFFFF))

    def test_addic_and_srawi_carry(self):
        c = cpu_with(D(12, 4, 3, -1), X(824, 3, 5, 1))            # addic r4,r3,-1 ; srawi r5,r3,1
        c.r[3] = 0xFFFFFFFF
        run(c, 1); self.assertEqual(c.r[4], 0xFFFFFFFE); self.assertTrue(c.xer & CA)
        run(c, 1); self.assertEqual(c.r[5], 0xFFFFFFFF); self.assertTrue(c.xer & CA)  # -1 >> 1, lost a 1

    def test_overflow_add(self):
        c = cpu_with(XO(266, 5, 3, 4, oe=1, rc=1)); c.r[3], c.r[4] = 0x7FFFFFFF, 1
        run(c, 1)
        self.assertEqual(c.r[5], 0x80000000)
        self.assertTrue(c.xer & OV and c.xer & SO)
        self.assertEqual(c.cr >> 28, 0b1001)                     # LT + SO

    def test_sraw_large_shift(self):
        c = cpu_with(X(792, 3, 5, 4)); c.r[3], c.r[4] = 0x80000001, 40
        run(c, 1); self.assertEqual(c.r[5], 0xFFFFFFFF); self.assertTrue(c.xer & CA)


class MulDiv(unittest.TestCase):
    def test_divw(self):
        c = cpu_with(XO(491, 5, 3, 4)); c.r[3], c.r[4] = (-7) & 0xFFFFFFFF, 2
        run(c, 1); self.assertEqual(c.r[5], (-3) & 0xFFFFFFFF)   # truncates toward zero

    def test_divw_edge_cases(self):
        c = cpu_with(XO(491, 5, 3, 4, oe=1)); c.r[3], c.r[4] = 0x80000000, 0xFFFFFFFF
        run(c, 1); self.assertTrue(c.xer & OV)
        c = cpu_with(XO(491, 5, 3, 4, oe=1)); c.r[3], c.r[4] = 5, 0
        run(c, 1); self.assertTrue(c.xer & OV); self.assertEqual(c.r[5], 0)

    def test_divwu_mulhwu_mullw(self):
        c = cpu_with(XO(459, 5, 3, 4), XO(11, 6, 3, 3), XO(235, 7, 3, 4))
        c.r[3], c.r[4] = 0xFFFFFFFF, 0x10
        run(c, 3)
        self.assertEqual(c.r[5], 0x0FFFFFFF)
        self.assertEqual(c.r[6], 0xFFFFFFFE)
        self.assertEqual(c.r[7], 0xFFFFFFF0)

    def test_mulhw_signed(self):
        c = cpu_with(XO(75, 5, 3, 4)); c.r[3], c.r[4] = 0xFFFFFFFF, 0xFFFFFFFF   # -1 * -1
        run(c, 1); self.assertEqual(c.r[5], 0)


class Compare(unittest.TestCase):
    def test_cmp_signed_vs_logical(self):
        c = cpu_with(X(0, 0, 3, 4), X(32, 1 << 2, 3, 4))         # cmpw cr0 ; cmplw cr1
        c.r[3], c.r[4] = 0xFFFFFFFF, 1
        run(c, 2)
        self.assertEqual(c.cr >> 28, 8)                          # -1 < 1
        self.assertEqual((c.cr >> 24) & 0xF, 4)                  # 0xFFFFFFFF > 1
    def test_cmpi_cmpli_branch(self):
        # cmpwi r3,0 ; bne +8 ; li r4,1 ; li r5,2
        c = cpu_with(D(11, 0, 3, 0), (16 << 26) | (4 << 21) | (2 << 16) | 8, D(14, 4, 0, 1), D(14, 5, 0, 2))
        c.r[3] = 3; run(c, 3)
        self.assertEqual((c.r[4], c.r[5]), (0, 2))


class LoadStore(unittest.TestCase):
    def test_lmw_stmw(self):
        c = cpu_with(D(47, 29, 1, 0), D(46, 26, 1, 0)); c.r[1] = 0x2000
        c.r[29], c.r[30], c.r[31] = 1, 2, 3
        run(c, 1)
        self.assertEqual([c.bus.rd32(0x2000 + 4 * i) for i in range(3)], [1, 2, 3])
        run(c, 1); self.assertEqual(c.r[26:29], [1, 2, 3])

    def test_lha_stwu_lswi(self):
        c = cpu_with(D(42, 3, 0, 0x2000), D(37, 3, 1, -8), X(597, 5, 4, 6))
        c.bus.wr16(0x2000, 0x8001); c.r[1] = 0x3000; c.r[4] = 0x2000
        run(c, 2)
        self.assertEqual(c.r[3], 0xFFFF8001); self.assertEqual(c.r[1], 0x2FF8)
        self.assertEqual(c.bus.rd32(0x2FF8), 0xFFFF8001)
        c.bus.wr32(0x2000, 0x41424344); c.bus.wr16(0x2004, 0x4546)
        run(c, 1); self.assertEqual((c.r[5], c.r[6]), (0x41424344, 0x45460000))


class Float(unittest.TestCase):
    def setf(self, c, i, x): c.f[i] = d_bits(x)

    def test_fctiwz(self):
        c = cpu_with(*[A(15, 2, 0, 1)] * 4)
        for x, want in ((-2.7, -2), (3.9e9, 0x7FFFFFFF), (-3.9e9, -0x80000000), (math.nan, -0x80000000)):
            self.setf(c, 1, x); c.step()
            self.assertEqual(c.f[2] & 0xFFFFFFFF, want & 0xFFFFFFFF, x)

    def test_frsp_and_single_ops(self):
        c = cpu_with(A(12, 2, 0, 1), A(25, 3, 1, 0, 1, op=59))
        self.setf(c, 1, 0.1)
        run(c, 2)
        self.assertEqual(bits_d(c.f[2]), struct.unpack('>f', struct.pack('>f', 0.1))[0])
        self.assertNotEqual(bits_d(c.f[2]), 0.1)
        self.assertEqual(bits_d(c.f[3]), struct.unpack('>f', struct.pack('>f', 0.1 * 0.1))[0])

    def test_lfs_stfs_fdivs_by_zero(self):
        c = cpu_with(D(48, 1, 0, 0x2000), A(18, 2, 1, 3, op=59), D(52, 2, 0, 0x2004))
        c.bus.wr32(0x2000, 0x40400000)                           # 3.0f
        self.setf(c, 3, 0.0)
        run(c, 3)
        self.assertEqual(c.bus.rd32(0x2004), 0x7F800000)         # +inf

    def test_fcmpu_and_unavailable(self):
        c = cpu_with(A(0, 1 << 2, 1, 2))
        self.setf(c, 1, 1.0); self.setf(c, 2, math.nan)
        run(c, 1); self.assertEqual((c.cr >> 24) & 0xF, 1)      # unordered
        c = cpu_with(A(72, 1, 0, 2)); c.msr = 0
        run(c, 1); self.assertEqual(c.pc, 0x800)                 # FP unavailable


class System(unittest.TestCase):
    def test_eie_eid_rfi_and_sprs(self):
        # mtspr EIE,r0 ; mtspr SPRG0,r3 ; mfspr r4,SPRG0 ; mtspr EID,r0
        def mt(n, rs): return X(467, rs, n & 31, n >> 5)
        def mf(rd, n): return X(339, rd, n & 31, n >> 5)
        c = cpu_with(mt(80, 0), mt(272, 3), mf(4, 272), mt(81, 0)); c.r[3] = 0x1234
        run(c, 2); self.assertTrue(c.msr & ppc.EE)
        run(c, 2); self.assertEqual(c.r[4], 0x1234); self.assertFalse(c.msr & ppc.EE)

    def test_etr_vector(self):
        c = cpu_with(); c.msr = ppc.IP | ppc.ME; c.immr_lo = 2; c.spr[560] = 0x1000
        self.assertEqual(c.exception(0x900, 0x1234), 0x400000 + 0x48)
        self.assertEqual(c.srr0, 0x1234); self.assertEqual(c.msr, ppc.IP | ppc.ME)
        c.spr[560] = 0x1080                                      # OERC = 10: 512 KB offset
        self.assertEqual(c.vector(0x100), 0x480008)


if __name__ == '__main__':
    unittest.main(verbosity=1)
