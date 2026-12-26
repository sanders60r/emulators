/* sh2acore.c: C SH-2A / SH2A-FPU core for the SH72543R (SH7254R group), the chip of the 2 MB
 * Denso SI6T / Polestar engine ECUs (3E10, 13A200, 13T300).
 *
 * Built from sh2core.c (the SH7058 SH-2E core, which stays as it is for the 1 MB ECUs) with
 * what the SH-2A adds, from the SH-2A, SH2A-FPU Software Manual (REJ09B0051-0300):
 *   - 32-bit instructions: MOVI20, MOVI20S, MOV.B/W/L and MOVU.B/W @(disp12), FMOV.S/D
 *     @(disp12), the bit instructions on @(disp12,Rn) (BAND/BOR/BXOR/BLD/BST/BSET/BCLR and the
 *     NOT forms);
 *   - 16-bit: MOV R0,@Rn+ / @-Rm,R0, MOVRT, NOTT, CLIPS/CLIPU (CS bit), DIVS/DIVU, MULR,
 *     SHAD/SHLD, BCLR/BSET/BST/BLD #imm3,Rn, JSR/N, JSR/N @@(disp8,TBR), RTS/N, RTV/N,
 *     LDC/STC TBR, MOVML.L / MOVMU.L, PREF;
 *   - register banks (15 on the SH7254R): saved on an interrupt that IBNR / IBCR allow,
 *     RESBANK, LDBANK / STBANK, overflow to the stack (SR.BO);
 *   - SR bits BO (14) and CS (13);
 *   - the SH2A-FPU: FPSCR.RM (round to nearest or toward zero), DN = 1 (denormals are zero),
 *     PR (double precision on DR pairs), SZ (64-bit FMOV), FSQRT, FCNVSD / FCNVDS, FSCHG.
 *
 * Memory: flash 2 MB at 0 (read directly), on-chip RAM 128 KB at 0xFFF80000 (read and written
 * directly); every other access goes to the peripherals in C (sh7254hw.c, included below) or,
 * without them, calls back into the Python bus (sh7254.py).
 *
 * Build: denso\build_sh2acore.bat (Visual Studio, /fp:strict).
 */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stddef.h>
#include <math.h>
#include <fenv.h>
#if defined(_MSC_VER) && defined(_M_X64)
#include <intrin.h>
#endif
#pragma fenv_access (on)

typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
typedef int8_t s8; typedef int16_t s16; typedef int32_t s32; typedef int64_t s64;

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

typedef u32 (*rd_fn)(u32 a, int n);
typedef void (*wr_fn)(u32 a, int n, u32 v);

#define NBANK 15
#define BANKW 20          /* entries: R0-R14 (0-14), MACH 15, VTO 16, PR 17, GBR 18, MACL 19 */

/* Shared with Python (sh2afast.State): keep the two layouts the same. */
typedef struct {
    u32 r[16], f[16];
    u32 sr, gbr, vbr, mach, macl, pr, pc, fpul, fpscr;
    u32 in_slot, slot, slot_pc, halted, trap;
    u64 icount, slot_pcrel;
    u32 tbr, ibnr, ibcr, last_vec;          /* ibnr: BE1 BE0 BOVE in bits 15-13, BN in 3-0 */
    u32 bank[NBANK][BANKW];
    u64 bank_saves, bank_overflows, unknown_ops;
} State;

struct Maps;
typedef struct {
    State s;
    u8 *flash, *ram;
    rd_fn rd; wr_fn wr;
    u32 *tr; u32 tr_cap, tr_n, tr_lo, tr_hi;
    u32 *rl; u32 rl_cap, rl_n, rl_nr, rl_rng[64][2];
    struct Maps *mp; u32 cur_pc;
    struct HW *hw;               /* the peripherals in C (sh7254hw.c), or NULL: all in Python */
    struct LogE *lg; u32 lg_cap, lg_n;   /* its log of peripheral accesses */
    u32 stop; u64 iend;       /* run_n: set stop to end the run early; icount at the end of the run */
} CPU;
static u32 hw_rd(CPU *c, u32 a, int n);
static void hw_wr(CPU *c, u32 a, int n, u32 v);
/* Coverage maps, all arrays owned by the caller (as sh2core.c, for trace_export.py):
   xc[FLASH_END/2]   times each instruction halfword ran
   fc, fpc[FLASH_END] data reads of each flash byte, last reading pc (pcs in skip[] left out)
   wc, wf, wl[RAMN]  writes to each RAM byte, first and last writing pc
   rc, rp[RAMN]      reads of each RAM byte, last reading pc
   rk[3*cap], rv[3*cap] every other access: key pc, address, size | 0x100 write | 0x80000000
                     used; value count, first, last (open hash, cap a power of 2) */
#define RAMN 0x20000u
struct Maps { u32 *xc, *fc, *fpc, *wc, *wf, *wl, *rc, *rp, *rk, *rv; u32 cap, n, lost, nskip, skip[16]; };
#define RL_WORDS 37

#define FLASH_END 0x200000u
#define RAM0 0xFFF80000u
#define RAM1 0xFFFA0000u

/* ------------------------------------------------------------------ memory */
static inline u32 be(const u8 *p, int n) {
    if (n == 1) return p[0];
    if (n == 2) return ((u32)p[0] << 8) | p[1];
    return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3];
}
static void trace(CPU *c, u32 a, int n, u32 w, u32 v) {
    if (c->tr_n < c->tr_cap) {
        u32 *p = c->tr + 4 * c->tr_n;
        p[0] = c->cur_pc; p[1] = a; p[2] = (u32)n | w; p[3] = v;
    }
    c->tr_n++;
}
static void map_io(struct Maps *m, u32 pc, u32 a, u32 sd, u32 v) {
    u32 h = (pc * 2654435761u ^ a * 40503u ^ sd * 97u) & (m->cap - 1), k;
    for (k = 0; k < m->cap; k++, h = (h + 1) & (m->cap - 1)) {
        u32 *q = m->rk + 3 * h, *w = m->rv + 3 * h;
        if (!(q[2] & 0x80000000u)) { q[0] = pc; q[1] = a; q[2] = sd | 0x80000000u; w[0] = 1; w[1] = w[2] = v; m->n++; return; }
        if (q[0] == pc && q[1] == a && q[2] == (sd | 0x80000000u)) { w[0]++; w[2] = v; return; }
    }
    m->lost++;
}
static void map_rd(CPU *c, u32 a, int n, u32 v) {
    struct Maps *m = c->mp; u32 pc = c->cur_pc, i, k;
    if (a < FLASH_END && a + n <= FLASH_END) {
        for (k = 0; k < m->nskip; k++) if (m->skip[k] == pc) return;
        for (i = 0; i < (u32)n; i++) { m->fc[a + i]++; m->fpc[a + i] = pc; }
    } else if (a >= RAM0 && a + n <= RAM1 && a + n > a) {
        for (i = 0; i < (u32)n; i++) { m->rc[a - RAM0 + i]++; m->rp[a - RAM0 + i] = pc; }
    } else map_io(m, pc, a, (u32)n, v);
}
static void map_wr(CPU *c, u32 a, int n, u32 v) {
    struct Maps *m = c->mp; u32 pc = c->cur_pc, i;
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) {
        for (i = 0; i < (u32)n; i++) { u32 j = a - RAM0 + i; if (!m->wc[j]) m->wf[j] = pc; m->wc[j]++; m->wl[j] = pc; }
    } else map_io(m, pc, a, (u32)n | 0x100u, v);
}
static inline u32 rd_(CPU *c, u32 a, int n) {
    if (a < FLASH_END && a + n <= FLASH_END) return be(c->flash + a, n);
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) return be(c->ram + (a - RAM0), n);
    if (c->hw && a >= 0xFFF00000u) return hw_rd(c, a, n);
    return c->rd(a, n);
}
static inline u32 rd(CPU *c, u32 a, int n) {
    u32 v = rd_(c, a, n);
    if (c->mp) map_rd(c, a, n, v);
    if (c->tr && a >= c->tr_lo && a < c->tr_hi) trace(c, a, n, 0, v);
    return v;
}
static inline void wr(CPU *c, u32 a, int n, u32 v) {
    v = n == 1 ? (v & 0xFF) : n == 2 ? (v & 0xFFFF) : v;
    if (c->mp) map_wr(c, a, n, v);
    if (c->tr && a >= c->tr_lo && a < c->tr_hi) trace(c, a, n, 0x100, v);
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) {
        u8 *p = c->ram + (a - RAM0);
        if (n == 1) p[0] = (u8)v;
        else if (n == 2) { p[0] = (u8)(v >> 8); p[1] = (u8)v; }
        else { p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v; }
        return;
    }
    if (c->hw && a >= 0xFFF00000u) { hw_wr(c, a, n, v); return; }
    c->wr(a, n, v);
}
#define RD8(a) rd(c, (a), 1)
#define RD16(a) rd(c, (a), 2)
#define RD32(a) rd(c, (a), 4)
#define WR8(a, v) wr(c, (a), 1, (v))
#define WR16(a, v) wr(c, (a), 2, (v))
#define WR32(a, v) wr(c, (a), 4, (v))
static inline u32 fetch(CPU *c, u32 pc) {
    return pc < FLASH_END - 1 ? ((u32)c->flash[pc] << 8) | c->flash[pc + 1] : rd_(c, pc, 2);
}

/* ------------------------------------------------------------------ cpu */
#define S (&c->s)
#define T_ (S->sr & 1)
#define SET_T(x) (S->sr = (S->sr & ~1u) | ((x) ? 1u : 0u))
#define N_ ((op >> 8) & 0xF)
#define M_ ((op >> 4) & 0xF)
#define SBIT 2u
#define QBIT 0x100u
#define MBIT 0x200u
#define CSBIT 0x2000u
#define BOBIT 0x4000u
#define SR_MASK 0x63F3u

static void exception(CPU *c, u32 vec, u32 ret_pc, int imask) {
    S->r[15] -= 4; WR32(S->r[15], S->sr);
    S->r[15] -= 4; WR32(S->r[15], ret_pc);
    if (imask >= 0) S->sr = (S->sr & ~0xF0u) | ((u32)imask << 4);
    S->last_vec = vec;
    S->pc = RD32(S->vbr + 4 * vec); S->in_slot = 0; S->halted = 0;
}
static inline void delayed(CPU *c, u32 pc, u32 target) { S->slot = target; S->in_slot = 1; S->slot_pc = pc; }
static inline u32 pcrel_base(CPU *c, u32 pc) {
    if (S->in_slot) { S->slot_pcrel++; return S->slot + 2; }
    return pc + 4;
}

typedef void (*op_fn)(CPU *c, u32 op, u32 pc);
#define OP(name) static void name(CPU *c, u32 op, u32 pc)
/* the second halfword of a 32-bit instruction; the step already set pc + 2 */
#define W2() (S->pc = pc + 4, fetch(c, pc + 2))

/* moves */
OP(mov_rr) { S->r[N_] = S->r[M_]; }
OP(mov_i) { S->r[N_] = (u32)(s32)(s8)(op & 0xFF); }
OP(movw_pc) { S->r[N_] = (u32)(s32)(s16)RD16(pcrel_base(c, pc) + (op & 0xFF) * 2); }
OP(movl_pc) { S->r[N_] = RD32((pcrel_base(c, pc) & ~3u) + (op & 0xFF) * 4); }
OP(mova) { S->r[0] = (pcrel_base(c, pc) & ~3u) + (op & 0xFF) * 4; }

static inline u32 ext(u32 v, int size) {
    return size == 1 ? (u32)(s32)(s8)v : size == 2 ? (u32)(s32)(s16)v : v;
}
#define LOADS(sz) \
OP(ld##sz##_rm) { S->r[N_] = ext(rd(c, S->r[M_], sz), sz); } \
OP(ld##sz##_rmp) { u32 n = N_, m = M_; u32 v = ext(rd(c, S->r[m], sz), sz); if (n != m) S->r[m] += sz; S->r[n] = v; } \
OP(ld##sz##_r0rm) { S->r[N_] = ext(rd(c, S->r[0] + S->r[M_], sz), sz); } \
OP(ld##sz##_drm) { S->r[N_] = ext(rd(c, S->r[M_] + (op & 0xF) * sz, sz), sz); } \
OP(ld##sz##_drm_r0) { S->r[0] = ext(rd(c, S->r[M_] + (op & 0xF) * sz, sz), sz); } \
OP(ld##sz##_gbr) { S->r[0] = ext(rd(c, S->gbr + (op & 0xFF) * sz, sz), sz); } \
OP(ld##sz##_mrm_r0) { u32 m = (op >> 8) & 0xF; S->r[m] -= sz; S->r[0] = ext(rd(c, S->r[m], sz), sz); }
#define STORES(sz) \
OP(st##sz##_rn) { wr(c, S->r[N_], sz, S->r[M_]); } \
OP(st##sz##_mrn) { u32 n = N_, m = M_; u32 v = S->r[m]; u32 a = S->r[n] - sz; wr(c, a, sz, v); S->r[n] = a; } \
OP(st##sz##_r0rn) { wr(c, S->r[0] + S->r[N_], sz, S->r[M_]); } \
OP(st##sz##_drn) { wr(c, S->r[N_] + (op & 0xF) * sz, sz, S->r[M_]); } \
OP(st##sz##_r0_drn) { wr(c, S->r[M_] + (op & 0xF) * sz, sz, S->r[0]); } \
OP(st##sz##_gbr) { wr(c, S->gbr + (op & 0xFF) * sz, sz, S->r[0]); } \
OP(st##sz##_r0_rnp) { u32 n = N_; wr(c, S->r[n], sz, S->r[0]); S->r[n] += sz; }
LOADS(1) LOADS(2) LOADS(4) STORES(1) STORES(2) STORES(4)

/* SH-2A 32-bit forms with first word 0011nnnnmmmm0001: the second word's top nibble says which */
static void fmov_disp12(CPU *c, u32 op, u32 w, u32 pc, int store);
OP(op3001) {
    u32 w = W2(), n = N_, m = M_, d = w & 0xFFF;
    switch (w >> 12) {
    case 0x0: WR8(S->r[n] + d, S->r[m]); break;
    case 0x1: WR16(S->r[n] + d * 2, S->r[m]); break;
    case 0x2: WR32(S->r[n] + d * 4, S->r[m]); break;
    case 0x3: fmov_disp12(c, op, w, pc, 1); break;
    case 0x4: S->r[n] = (u32)(s32)(s8)RD8(S->r[m] + d); break;
    case 0x5: S->r[n] = (u32)(s32)(s16)RD16(S->r[m] + d * 2); break;
    case 0x6: S->r[n] = RD32(S->r[m] + d * 4); break;
    case 0x7: fmov_disp12(c, op, w, pc, 0); break;
    case 0x8: S->r[n] = RD8(S->r[m] + d); break;
    case 0x9: S->r[n] = RD16(S->r[m] + d * 2); break;
    default: S->unknown_ops++; S->pc = pc + 2; S->in_slot = 0; exception(c, 4, pc, -1); break;
    }
}
/* 0011nnnn0iii1001: bit operations on the byte at @(disp12, Rn) */
OP(op3009) {
    u32 w = W2(), a = S->r[N_] + (w & 0xFFF), b = (op >> 4) & 7, v, bit;
    if (op & 0x80) { S->unknown_ops++; exception(c, 4, pc, -1); return; }
    v = RD8(a); bit = (v >> b) & 1;
    switch (w >> 12) {
    case 0x0: WR8(a, v & ~(1u << b)); break;                 /* BCLR.B */
    case 0x1: WR8(a, v | (1u << b)); break;                  /* BSET.B */
    case 0x2: WR8(a, T_ ? v | (1u << b) : v & ~(1u << b)); break;   /* BST.B */
    case 0x3: SET_T(bit); break;                             /* BLD.B */
    case 0x4: SET_T(T_ & bit); break;                        /* BAND.B */
    case 0x5: SET_T(T_ | bit); break;                        /* BOR.B */
    case 0x6: SET_T(T_ ^ bit); break;                        /* BXOR.B */
    case 0xB: SET_T(!bit); break;                            /* BLDNOT.B */
    case 0xC: SET_T(T_ & !bit); break;                       /* BANDNOT.B */
    case 0xD: SET_T(T_ | !bit); break;                       /* BORNOT.B */
    default: S->unknown_ops++; exception(c, 4, pc, -1); break;
    }
}
OP(movi20) { u32 w = W2(); u32 v = ((op & 0xF0) << 12) | w; S->r[N_] = (u32)(((s32)(v << 12)) >> 12); }
OP(movi20s) { u32 w = W2(); u32 v = ((op & 0xF0) << 12) | w; S->r[N_] = (u32)(((s32)(v << 12)) >> 4); }
/* 16-bit bit operations on Rn: 10000110nnnnXiii (BCLR / BSET), 10000111nnnnXiii (BST / BLD) */
OP(bclr_set_r) { u32 n = (op >> 4) & 0xF, b = op & 7; if (op & 8) S->r[n] |= 1u << b; else S->r[n] &= ~(1u << b); }
OP(bst_ld_r) {
    u32 n = (op >> 4) & 0xF, b = op & 7;
    if (op & 8) SET_T((S->r[n] >> b) & 1);
    else if (T_) S->r[n] |= 1u << b; else S->r[n] &= ~(1u << b);
}
OP(movrt) { S->r[N_] = T_ ^ 1u; }
OP(nott) { SET_T(!T_); }
OP(pref) { (void)c; (void)op; (void)pc; }
OP(movml_push) {   /* MOVML.L Rm,@-R15: Rm..R0 (R15 slot = PR) */
    int i, m = (int)((op >> 8) & 0xF);
    for (i = m; i >= 0; i--) { u32 v = i == 15 ? S->pr : S->r[i]; S->r[15] -= 4; WR32(S->r[15], v); }
}
OP(movml_pop) {    /* MOVML.L @R15+,Rn: R0..Rn (R15 slot = PR) */
    int i, n = (int)((op >> 8) & 0xF);
    for (i = 0; i <= n; i++) { u32 v = RD32(S->r[15]); if (i == 15) S->pr = v; else S->r[i] = v; S->r[15] += 4; }
}
OP(movmu_push) {   /* MOVMU.L Rm,@-R15: PR, R14..Rm */
    int i, m = (int)((op >> 8) & 0xF);
    S->r[15] -= 4; WR32(S->r[15], S->pr);
    for (i = 14; i >= m; i--) { S->r[15] -= 4; WR32(S->r[15], S->r[i]); }
}
OP(movmu_pop) {    /* MOVMU.L @R15+,Rn: Rn..R14, PR */
    int i, n = (int)((op >> 8) & 0xF);
    for (i = n; i <= 14; i++) { S->r[i] = RD32(S->r[15]); S->r[15] += 4; }
    S->pr = RD32(S->r[15]); S->r[15] += 4;
}

/* arithmetic */
OP(add) { S->r[N_] += S->r[M_]; }
OP(addi) { S->r[N_] += (u32)(s32)(s8)(op & 0xFF); }
OP(addc) { u32 n = N_; u64 s = (u64)S->r[n] + S->r[M_] + T_; S->r[n] = (u32)s; SET_T(s >> 32); }
OP(addv) { u32 n = N_; s64 s = (s64)(s32)S->r[n] + (s32)S->r[M_]; S->r[n] = (u32)s; SET_T(s > 0x7FFFFFFFLL || s < -0x80000000LL); }
OP(sub) { S->r[N_] -= S->r[M_]; }
OP(subc) { u32 n = N_; s64 s = (s64)S->r[n] - (s64)S->r[M_] - T_; S->r[n] = (u32)s; SET_T(s < 0); }
OP(subv) { u32 n = N_; s64 s = (s64)(s32)S->r[n] - (s32)S->r[M_]; S->r[n] = (u32)s; SET_T(s > 0x7FFFFFFFLL || s < -0x80000000LL); }
OP(neg) { S->r[N_] = 0u - S->r[M_]; }
OP(negc) { s64 s = 0 - (s64)S->r[M_] - T_; S->r[N_] = (u32)s; SET_T(s < 0); }
OP(cmp_eq) { SET_T(S->r[N_] == S->r[M_]); }
OP(cmp_hs) { SET_T(S->r[N_] >= S->r[M_]); }
OP(cmp_ge) { SET_T((s32)S->r[N_] >= (s32)S->r[M_]); }
OP(cmp_hi) { SET_T(S->r[N_] > S->r[M_]); }
OP(cmp_gt) { SET_T((s32)S->r[N_] > (s32)S->r[M_]); }
OP(cmp_str) {
    u32 x = S->r[N_] ^ S->r[M_];
    SET_T(!(x & 0xFF) || !(x & 0xFF00) || !(x & 0xFF0000) || !(x & 0xFF000000));
}
OP(cmpeq_i) { SET_T(S->r[0] == (u32)(s32)(s8)(op & 0xFF)); }
OP(cmppz) { SET_T((s32)S->r[N_] >= 0); }
OP(cmppl) { SET_T((s32)S->r[N_] > 0); }
OP(dt) { u32 n = N_; S->r[n] -= 1; SET_T(S->r[n] == 0); }
OP(exts_b) { S->r[N_] = (u32)(s32)(s8)S->r[M_]; }
OP(exts_w) { S->r[N_] = (u32)(s32)(s16)S->r[M_]; }
OP(extu_b) { S->r[N_] = S->r[M_] & 0xFF; }
OP(extu_w) { S->r[N_] = S->r[M_] & 0xFFFF; }
OP(mull) { S->macl = S->r[N_] * S->r[M_]; }
OP(mulr) { S->r[N_] = S->r[0] * S->r[N_]; }
OP(mulsw) { S->macl = (u32)((s32)(s16)S->r[N_] * (s32)(s16)S->r[M_]); }
OP(muluw) { S->macl = (S->r[N_] & 0xFFFF) * (S->r[M_] & 0xFFFF); }
OP(dmuls) { u64 p = (u64)((s64)(s32)S->r[N_] * (s64)(s32)S->r[M_]); S->mach = (u32)(p >> 32); S->macl = (u32)p; }
OP(dmulu) { u64 p = (u64)S->r[N_] * S->r[M_]; S->mach = (u32)(p >> 32); S->macl = (u32)p; }
OP(divs) {
    u32 n = N_; s32 d = (s32)S->r[0], x = (s32)S->r[n];
    if (d == 0) { exception(c, 17, pc, -1); return; }
    if (d == -1 && x == (s32)0x80000000) { exception(c, 18, pc, -1); return; }
    S->r[n] = (u32)(x / d);
}
OP(divu) {
    u32 n = N_;
    if (S->r[0] == 0) { exception(c, 17, pc, -1); return; }
    S->r[n] = S->r[n] / S->r[0];
}
OP(clips_b) { u32 n = N_; s32 v = (s32)S->r[n]; if (v > 0x7F) { S->r[n] = 0x7F; S->sr |= CSBIT; } else if (v < -0x80) { S->r[n] = 0xFFFFFF80u; S->sr |= CSBIT; } }
OP(clips_w) { u32 n = N_; s32 v = (s32)S->r[n]; if (v > 0x7FFF) { S->r[n] = 0x7FFF; S->sr |= CSBIT; } else if (v < -0x8000) { S->r[n] = 0xFFFF8000u; S->sr |= CSBIT; } }
OP(clipu_b) { u32 n = N_; if (S->r[n] > 0xFF) { S->r[n] = 0xFF; S->sr |= CSBIT; } }
OP(clipu_w) { u32 n = N_; if (S->r[n] > 0xFFFF) { S->r[n] = 0xFFFF; S->sr |= CSBIT; } }
OP(div0s) {
    u32 q = S->r[N_] >> 31, m = S->r[M_] >> 31;
    S->sr = (S->sr & ~(QBIT | MBIT)) | (q << 8) | (m << 9); SET_T(q != m);
}
OP(div0u) { S->sr &= ~(QBIT | MBIT | 1u); }
OP(div1) {
    u32 n = N_, m = M_;
    u32 old_q = (S->sr >> 8) & 1, M = (S->sr >> 9) & 1;
    u32 q = (S->r[n] >> 31) & 1;
    u32 rn = (S->r[n] << 1) | T_;
    u32 tmp0 = rn, rmv = S->r[m]; int carry;
    if (old_q == M) { rn = rn - rmv; carry = rn > tmp0; }
    else { rn = rn + rmv; carry = rn < tmp0; }
    if (M == 0) q = (q == 0) ? (u32)carry : (u32)!carry;
    else q = (q == 0) ? (u32)!carry : (u32)carry;
    S->r[n] = rn;
    S->sr = (S->sr & ~QBIT) | (q << 8); SET_T(q == M);
}
OP(macl_) {
    u32 n = N_, m = M_;
    s32 tn = (s32)RD32(S->r[n]); S->r[n] += 4;
    s32 tm = (s32)RD32(S->r[m]); S->r[m] += 4;
    u64 p = (u64)((s64)tn * (s64)tm);
    u32 res2 = (u32)(p >> 32), res0 = (u32)p;
    if (S->sr & SBIT) {
        u32 r0 = S->macl + res0;
        if (S->macl > r0) res2 += 1;
        res2 = res2 + (S->mach & 0xFFFF);
        if ((s32)res2 < 0 && res2 < 0xFFFF8000u) { res2 = 0x00008000; r0 = 0; }
        if ((s32)res2 > 0 && res2 > 0x00007FFFu) { res2 = 0x00007FFF; r0 = 0xFFFFFFFFu; }
        S->mach = res2; S->macl = r0;
    } else {
        u64 mac = (((u64)S->mach << 32) | S->macl) + p;
        S->mach = (u32)(mac >> 32); S->macl = (u32)mac;
    }
}
OP(macw_) {
    u32 n = N_, m = M_;
    s32 a = (s16)RD16(S->r[n]); S->r[n] += 2;
    s32 b = (s16)RD16(S->r[m]); S->r[m] += 2;
    s64 prod = (s64)a * b;
    if (S->sr & SBIT) {
        s64 v = (s64)(s32)S->macl + prod;
        S->macl = v > 0x7FFFFFFFLL ? 0x7FFFFFFFu : v < -0x80000000LL ? 0x80000000u : (u32)v;
    } else {
        u64 mac = (((u64)S->mach << 32) | S->macl) + (u64)prod;
        S->mach = (u32)(mac >> 32); S->macl = (u32)mac;
    }
}

/* logic */
OP(and_) { S->r[N_] &= S->r[M_]; }
OP(or_) { S->r[N_] |= S->r[M_]; }
OP(xor_) { S->r[N_] ^= S->r[M_]; }
OP(not_) { S->r[N_] = ~S->r[M_]; }
OP(tst) { SET_T((S->r[N_] & S->r[M_]) == 0); }
OP(and_i) { S->r[0] &= op & 0xFF; }
OP(or_i) { S->r[0] |= op & 0xFF; }
OP(xor_i) { S->r[0] ^= op & 0xFF; }
OP(tst_i) { SET_T((S->r[0] & op & 0xFF) == 0); }
OP(tstb_gbr) { u32 v = RD8(S->gbr + S->r[0]); SET_T((v & op & 0xFF) == 0); }
OP(andb_gbr) { u32 a = S->gbr + S->r[0]; WR8(a, RD8(a) & op & 0xFF); }
OP(orb_gbr) { u32 a = S->gbr + S->r[0]; WR8(a, RD8(a) | (op & 0xFF)); }
OP(xorb_gbr) { u32 a = S->gbr + S->r[0]; WR8(a, RD8(a) ^ (op & 0xFF)); }
OP(tas) { u32 a = S->r[N_]; u32 v = RD8(a); SET_T(v == 0); WR8(a, v | 0x80); }
OP(swapb) { u32 v = S->r[M_]; S->r[N_] = (v & 0xFFFF0000u) | ((v & 0xFF) << 8) | ((v >> 8) & 0xFF); }
OP(swapw) { u32 v = S->r[M_]; S->r[N_] = (v << 16) | (v >> 16); }
OP(xtrct) { u32 n = N_; S->r[n] = (S->r[M_] << 16) | (S->r[n] >> 16); }

/* shifts */
OP(shll) { u32 n = N_; SET_T(S->r[n] >> 31); S->r[n] <<= 1; }
OP(shlr) { u32 n = N_; SET_T(S->r[n] & 1); S->r[n] >>= 1; }
OP(shar) { u32 n = N_, v = S->r[n]; SET_T(v & 1); S->r[n] = (v >> 1) | (v & 0x80000000u); }
OP(rotl) { u32 n = N_, v = S->r[n]; SET_T(v >> 31); S->r[n] = (v << 1) | (v >> 31); }
OP(rotr) { u32 n = N_, v = S->r[n]; SET_T(v & 1); S->r[n] = (v >> 1) | ((v & 1) << 31); }
OP(rotcl) { u32 n = N_, v = S->r[n], t = T_; SET_T(v >> 31); S->r[n] = (v << 1) | t; }
OP(rotcr) { u32 n = N_, v = S->r[n], t = T_; SET_T(v & 1); S->r[n] = (v >> 1) | (t << 31); }
OP(shll2) { S->r[N_] <<= 2; } OP(shlr2) { S->r[N_] >>= 2; }
OP(shll8) { S->r[N_] <<= 8; } OP(shlr8) { S->r[N_] >>= 8; }
OP(shll16) { S->r[N_] <<= 16; } OP(shlr16) { S->r[N_] >>= 16; }
OP(shad) {
    u32 n = N_; s32 s = (s32)S->r[M_];
    if (s >= 0) S->r[n] <<= (s & 31);
    else if ((s & 31) == 0) S->r[n] = (s32)S->r[n] < 0 ? 0xFFFFFFFFu : 0;
    else S->r[n] = (u32)((s32)S->r[n] >> ((~s & 31) + 1));
}
OP(shld) {
    u32 n = N_; s32 s = (s32)S->r[M_];
    if (s >= 0) S->r[n] <<= (s & 31);
    else if ((s & 31) == 0) S->r[n] = 0;
    else S->r[n] >>= ((~s & 31) + 1);
}

/* branches */
#define D8 ((u32)(s32)(s8)(op & 0xFF) * 2)
#define D12 ((u32)(((s32)((op & 0xFFF) << 20)) >> 20) * 2)
OP(bt) { if (T_) S->pc = pc + 4 + D8; }
OP(bf) { if (!T_) S->pc = pc + 4 + D8; }
OP(bts) { if (T_) delayed(c, pc, pc + 4 + D8); }
OP(bfs) { if (!T_) delayed(c, pc, pc + 4 + D8); }
OP(bra) { delayed(c, pc, pc + 4 + D12); }
OP(bsr) { S->pr = pc + 4; delayed(c, pc, pc + 4 + D12); }
OP(braf) { delayed(c, pc, pc + 4 + S->r[N_]); }
OP(bsrf) { S->pr = pc + 4; delayed(c, pc, pc + 4 + S->r[N_]); }
OP(jmp) { delayed(c, pc, S->r[N_]); }
OP(jsr) { S->pr = pc + 4; delayed(c, pc, S->r[N_]); }
OP(rts) { delayed(c, pc, S->pr); }
OP(jsrn) { S->pr = pc + 2; S->pc = S->r[N_]; }
OP(jsrn_tbr) { S->pr = pc + 2; S->pc = RD32(S->tbr + (op & 0xFF) * 4); }
OP(rtsn) { S->pc = S->pr; }
OP(rtvn) { S->r[0] = S->r[N_]; S->pc = S->pr; }
OP(rte) {
    u32 target = RD32(S->r[15]); S->r[15] += 4;
    S->sr = RD32(S->r[15]) & SR_MASK; S->r[15] += 4;
    delayed(c, pc, target);
}
OP(trapa) { exception(c, op & 0xFF, pc + 2, -1); }

/* register banks */
OP(resbank) {
    int i;
    if (!(S->sr & BOBIT)) {
        u32 bn = S->ibnr & 0xF, *b;
        if (bn == 0) { exception(c, 16, pc, -1); return; }      /* bank underflow */
        bn--; S->ibnr = (S->ibnr & ~0xFu) | bn; b = S->bank[bn];
        for (i = 0; i < 15; i++) S->r[i] = b[i];
        S->mach = b[15]; S->pr = b[17]; S->gbr = b[18]; S->macl = b[19];
    } else {
        for (i = 0; i <= 14; i++) { S->r[i] = RD32(S->r[15]); S->r[15] += 4; }
        S->pr = RD32(S->r[15]); S->r[15] += 4;
        S->gbr = RD32(S->r[15]); S->r[15] += 4;
        S->mach = RD32(S->r[15]); S->r[15] += 4;
        S->macl = RD32(S->r[15]); S->r[15] += 4;
    }
}
static u32 *bank_slot(CPU *c, u32 a) {
    u32 bn = (a >> 7) & 0x1FF, en = (a >> 2) & 0x1F;
    if (bn >= NBANK || en >= BANKW) return 0;
    return &S->bank[bn][en];
}
OP(ldbank) { u32 *p = bank_slot(c, S->r[N_]); S->r[0] = p ? *p : 0; }
OP(stbank) { u32 *p = bank_slot(c, S->r[N_]); if (p) *p = S->r[0]; }

/* system */
OP(nop) { (void)c; (void)op; (void)pc; }
OP(clrt) { SET_T(0); }
OP(sett) { SET_T(1); }
OP(clrmac) { S->mach = S->macl = 0; }
OP(movt) { S->r[N_] = T_; }
OP(sleep_) { S->halted = 1; }

/* FPSCR (SH2A-FPU): RM 1-0, flags 6-2 (I U O Z V), enables 11-7, causes 17-12 (E at 17),
   DN 18 (always 1), PR 19, SZ 20, QIS 22 */
#define F_V (1u << 6)
#define F_Z (1u << 5)
#define E_V (1u << 11)
#define E_Z (1u << 10)
#define C_V (1u << 16)
#define C_Z (1u << 15)
#define C_ALL (0x3Fu << 12)
#define PRBIT (1u << 19)
#define SZBIT (1u << 20)
#define DNBIT (1u << 18)
#define FPSCR_W ((1u << 22) | SZBIT | PRBIT | 0x3FFFFu)

enum { R_SR, R_GBR, R_VBR, R_MACH, R_MACL, R_PR, R_FPUL, R_FPSCR, R_TBR };
static inline u32 *regp(CPU *c, int id) {
    switch (id) {
    case R_SR: return &S->sr; case R_GBR: return &S->gbr; case R_VBR: return &S->vbr;
    case R_MACH: return &S->mach; case R_MACL: return &S->macl; case R_PR: return &S->pr;
    case R_FPUL: return &S->fpul; case R_TBR: return &S->tbr; default: return &S->fpscr;
    }
}
static inline void wrreg(CPU *c, int id, u32 v) {
    if (id == R_SR) v &= SR_MASK;
    else if (id == R_FPSCR) v = (v & FPSCR_W) | DNBIT;
    *regp(c, id) = v;
}
#define SYSREG(nm, id) \
OP(sts_##nm) { S->r[N_] = *regp(c, id); } \
OP(stsl_##nm) { u32 n = N_; u32 a = S->r[n] - 4; WR32(a, *regp(c, id)); S->r[n] = a; } \
OP(lds_##nm) { wrreg(c, id, S->r[N_]); } \
OP(ldsl_##nm) { u32 n = N_; u32 v = RD32(S->r[n]); S->r[n] += 4; wrreg(c, id, v); }
SYSREG(sr, R_SR) SYSREG(gbr, R_GBR) SYSREG(vbr, R_VBR) SYSREG(mach, R_MACH) SYSREG(macl, R_MACL)
SYSREG(pr, R_PR) SYSREG(fpul, R_FPUL) SYSREG(fpscr, R_FPSCR) SYSREG(tbr, R_TBR)

/* ------------------------------------------------------------------ FPU (SH2A-FPU) */
/* Values are kept as raw bits. Single: FRn. Double: DRn = FR(n) high word, FR(n+1) low word.
   The SH FPU marks a signaling NaN by the top fraction bit SET (the opposite of IEEE 754's
   usual convention); its default qNaN is 0x7FBFFFFF (single), 0x7FF7FFFF FFFFFFFF (double).
   DN = 1: a denormal operand is taken as zero of its sign and a denormal result becomes zero. */
enum { TZ, TN, TI, TQ, TS };
#define QNAN_S 0x7FBFFFFFu
#define QNAN_D 0x7FF7FFFFFFFFFFFFull
static inline int ftype_s(u32 x) {
    u32 a = x & 0x7FFFFFFFu;
    if (a < 0x00800000u) return TZ;
    if (a < 0x7F800000u) return TN;
    if (a == 0x7F800000u) return TI;
    return (a & 0x00400000u) ? TS : TQ;
}
static inline int ftype_d(u64 x) {
    u64 a = x & 0x7FFFFFFFFFFFFFFFull;
    if (a < 0x0010000000000000ull) return TZ;
    if (a < 0x7FF0000000000000ull) return TN;
    if (a == 0x7FF0000000000000ull) return TI;
    return (a & 0x0008000000000000ull) ? TS : TQ;
}
static inline double val_s(u32 x) { float f; if (ftype_s(x) == TZ) x &= 0x80000000u; memcpy(&f, &x, 4); return (double)f; }
static inline double val_d(u64 x) { double d; if (ftype_d(x) == TZ) x &= 0x8000000000000000ull; memcpy(&d, &x, 8); return d; }
static inline u64 getd(CPU *c, u32 n) { return ((u64)S->f[n & 14] << 32) | S->f[(n & 14) + 1]; }
static inline void setd(CPU *c, u32 n, u64 v) { S->f[n & 14] = (u32)(v >> 32); S->f[(n & 14) + 1] = (u32)v; }
/* the host rounding mode; on x64 it is two bits of MXCSR, much quicker than the library calls */
#if defined(_MSC_VER) && defined(_M_X64)
#define FE_ZERO_ 0x6000
#define FE_NEAR_ 0
static inline int rm_get(void) { return (int)(_mm_getcsr() & 0x6000u); }
static inline void rm_set(int m) { u32 v = _mm_getcsr(); if ((int)(v & 0x6000u) != m) _mm_setcsr((v & ~0x6000u) | (u32)m); }
#else
#define FE_ZERO_ FE_TOWARDZERO
#define FE_NEAR_ FE_TONEAREST
#define rm_get() fegetround()
#define rm_set(m) fesetround(m)
#endif
static inline int rmode(CPU *c) { return (S->fpscr & 3) == 1 ? FE_ZERO_ : FE_NEAR_; }
/* a double result -> single bits under the current rounding mode, denormal -> zero */
static u32 to_s(CPU *c, double v) {
    volatile float f; u32 x; int old = rm_get();
    rm_set(rmode(c)); f = (float)v; rm_set(old);
    memcpy(&x, (const void *)&f, 4);
    if ((x & 0x7F800000u) == 0) x &= 0x80000000u;
    return x;
}
static u64 to_d(double v) {
    u64 x; memcpy(&x, &v, 8);
    if ((x & 0x7FF0000000000000ull) == 0) x &= 0x8000000000000000ull;
    return x;
}
static void f_invalid(CPU *c) { S->fpscr |= C_V | F_V; if (S->fpscr & E_V) S->trap = 1; }
static void f_dz(CPU *c) { S->fpscr |= C_Z | F_Z; if (S->fpscr & E_Z) S->trap = 1; }
#define FPU_BEGIN S->fpscr &= ~C_ALL; S->trap = 0;
#define FPU_TRAP() do { S->trap = 0; exception(c, 13, pc, -1); return; } while (0)
#define PR_ (S->fpscr & PRBIT)
#define SZ_ (S->fpscr & SZBIT)

/* the arithmetic: kind 0 add, 1 sub, 2 mul, 3 div (x op y = FRn op FRm), on doubles a / b
   whose types are ta / tb; returns 1 with *nan set for an invalid or NaN result */
static int farith(CPU *c, int kind, int ta, int tb, int sa, int sb, double a, double b, double *r, int *nan) {
    int old = rm_get(); volatile double v;
    *nan = 0;
    if (ta == TS || tb == TS) { f_invalid(c); *nan = 1; return 1; }
    if (ta == TQ || tb == TQ) { *nan = 1; return 1; }
    if (kind == 1) { sb ^= 1; b = -b; kind = 0; }
    if (kind == 0 && ta == TI && tb == TI && sa != sb) { f_invalid(c); *nan = 1; return 1; }
    if (kind == 2 && ((ta == TI && tb == TZ) || (ta == TZ && tb == TI))) { f_invalid(c); *nan = 1; return 1; }
    if (kind == 3) {
        if ((ta == TZ && tb == TZ) || (ta == TI && tb == TI)) { f_invalid(c); *nan = 1; return 1; }
        if (tb == TZ && ta != TI) f_dz(c);
        if (tb == TZ) { *r = (sa ^ sb) ? -INFINITY : INFINITY; return 0; }
    }
    if (kind == 0 && ta == TZ && tb == TZ) {
        /* -0 + -0 = -0; otherwise +0 (or -0 toward minus infinity, not used here) */
        *r = (sa && sb) ? -0.0 : 0.0; return 0;
    }
    if (ta == TZ) a = sa ? -0.0 : 0.0;
    if (tb == TZ) b = sb ? -0.0 : 0.0;
    rm_set(rmode(c));
    v = kind == 0 ? a + b : kind == 2 ? a * b : a / b;
    rm_set(old);
    *r = v; return 0;
}
static void fop(CPU *c, u32 op, u32 pc, int kind) {
    u32 n = N_, m = M_; double r; int nan;
    FPU_BEGIN
    if (PR_) {
        u64 x = getd(c, n), y = getd(c, m);
        farith(c, kind, ftype_d(x), ftype_d(y), (int)(x >> 63), (int)(y >> 63), val_d(x), val_d(y), &r, &nan);
        if (S->trap) FPU_TRAP();
        if (nan) setd(c, n, QNAN_D);
        else { volatile double rr = r; setd(c, n, to_d(rr)); }
    } else {
        u32 x = S->f[n], y = S->f[m];
        farith(c, kind, ftype_s(x), ftype_s(y), (int)(x >> 31), (int)(y >> 31), val_s(x), val_s(y), &r, &nan);
        if (S->trap) FPU_TRAP();
        S->f[n] = nan ? QNAN_S : to_s(c, r);
    }
}
OP(fadd_) { fop(c, op, pc, 0); }
OP(fsub_) { fop(c, op, pc, 1); }
OP(fmul_) { fop(c, op, pc, 2); }
OP(fdiv_) { fop(c, op, pc, 3); }
OP(fmac_) {             /* FR0 * FRm + FRn, single only, one rounding */
    u32 n = N_, m = M_, x0 = S->f[0], xm = S->f[m], xn = S->f[n];
    int t0 = ftype_s(x0), tm = ftype_s(xm), tn = ftype_s(xn), s, old; double p, r; volatile double v;
    FPU_BEGIN
    if (t0 == TS || tm == TS || tn == TS) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN_S; return; }
    if (t0 == TQ || tm == TQ || tn == TQ) { S->f[n] = QNAN_S; return; }
    if ((t0 == TI && tm == TZ) || (t0 == TZ && tm == TI)) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN_S; return; }
    s = (int)((x0 ^ xm) >> 31);
    if ((t0 == TI || tm == TI) && tn == TI && s != (int)(xn >> 31)) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN_S; return; }
    p = val_s(x0) * val_s(xm);                  /* exact in double */
    if (t0 == TZ || tm == TZ) p = s ? -0.0 : 0.0;
    old = rm_get(); rm_set(rmode(c));
    v = p + (tn == TZ ? ((xn >> 31) ? -0.0 : 0.0) : val_s(xn));
    rm_set(old); r = v;
    S->f[n] = to_s(c, r);
}
static int fcmp_chk(int ta, int tb, int sa, int sb, double a, double b) {   /* a = FRn, b = FRm */
    if (ta == TS || tb == TS) return -2;
    if (ta == TQ || tb == TQ) return -1;
    if (ta == TZ) a = 0.0;
    if (tb == TZ) b = 0.0;
    (void)sa; (void)sb;
    return a == b ? 0 : a > b ? 1 : 2;
}
static void fcmp(CPU *c, u32 op, u32 pc, int gt) {
    int r;
    FPU_BEGIN
    if (PR_) { u64 x = getd(c, N_), y = getd(c, M_);
        r = fcmp_chk(ftype_d(x), ftype_d(y), (int)(x >> 63), (int)(y >> 63), val_d(x), val_d(y)); }
    else { u32 x = S->f[N_], y = S->f[M_];
        r = fcmp_chk(ftype_s(x), ftype_s(y), (int)(x >> 31), (int)(y >> 31), val_s(x), val_s(y)); }
    if (r == -2 || (gt && r == -1)) { f_invalid(c); if (S->trap) FPU_TRAP(); SET_T(0); return; }
    SET_T(r == (gt ? 1 : 0));
}
OP(fcmp_eq) { fcmp(c, op, pc, 0); }
OP(fcmp_gt) { fcmp(c, op, pc, 1); }
OP(fneg_) { if (PR_) S->f[N_ & 14] ^= 0x80000000u; else S->f[N_] ^= 0x80000000u; }
OP(fabs_) { if (PR_) S->f[N_ & 14] &= 0x7FFFFFFFu; else S->f[N_] &= 0x7FFFFFFFu; }
OP(fsqrt_) {
    u32 n = N_; int old; volatile double v;
    FPU_BEGIN
    if (PR_) {
        u64 x = getd(c, n); int t = ftype_d(x);
        if (t == TS || (t != TZ && t != TQ && (x >> 63))) { f_invalid(c); if (S->trap) FPU_TRAP(); setd(c, n, QNAN_D); return; }
        if (t == TQ) { setd(c, n, QNAN_D); return; }
        if (t == TZ || t == TI) return;
        old = rm_get(); rm_set(rmode(c)); v = sqrt(val_d(x)); rm_set(old);
        setd(c, n, to_d(v));
    } else {
        u32 x = S->f[n]; int t = ftype_s(x);
        if (t == TS || (t != TZ && t != TQ && (x >> 31))) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN_S; return; }
        if (t == TQ) { S->f[n] = QNAN_S; return; }
        if (t == TZ) { S->f[n] &= 0x80000000u; return; }
        if (t == TI) return;
        v = sqrt(val_s(x));                    /* correctly rounded in double; then to single */
        S->f[n] = to_s(c, v);
    }
}
OP(ftrc_) {
    double v; int t, bad = -1;
    FPU_BEGIN
    if (PR_) { u64 x = getd(c, N_); t = ftype_d(x); v = val_d(x); }
    else { u32 x = S->f[N_]; t = ftype_s(x); v = val_s(x); }
    if (t == TS || t == TQ) bad = 1;
    else if (t == TI) bad = v > 0 ? 0 : 1;
    else if (v >= 2147483648.0) bad = 0;
    else if (v <= -2147483649.0) bad = 1;
    if (bad >= 0) { f_invalid(c); if (S->trap) FPU_TRAP(); S->fpul = bad ? 0x80000000u : 0x7FFFFFFFu; return; }
    S->fpul = (u32)(s32)v;                    /* toward zero */
}
OP(float_) {
    FPU_BEGIN
    if (PR_) setd(c, N_, to_d((double)(s32)S->fpul));
    else S->f[N_] = to_s(c, (double)(s32)S->fpul);
}
OP(fcnvsd) { u32 x = S->fpul; int t = ftype_s(x); FPU_BEGIN
    if (t == TS) { f_invalid(c); if (S->trap) FPU_TRAP(); setd(c, N_, QNAN_D); return; }
    if (t == TQ) { setd(c, N_, QNAN_D); return; }
    setd(c, N_, to_d(val_s(x))); }
OP(fcnvds) { u64 x = getd(c, N_); int t = ftype_d(x); FPU_BEGIN
    if (t == TS) { f_invalid(c); if (S->trap) FPU_TRAP(); S->fpul = QNAN_S; return; }
    if (t == TQ) { S->fpul = QNAN_S; return; }
    S->fpul = to_s(c, val_d(x)); }
OP(fschg) { S->fpscr ^= SZBIT; }
/* FMOV: SZ = 1 moves register pairs (DRn = FRn, FRn+1) as 64 bits */
OP(fmov_) { if (SZ_) setd(c, N_, getd(c, M_)); else S->f[N_] = S->f[M_]; }
static void ld64(CPU *c, u32 n, u32 a) { u32 h = RD32(a), l = RD32(a + 4); S->f[n & 14] = h; S->f[(n & 14) + 1] = l; }
static void st64(CPU *c, u32 m, u32 a) { WR32(a, S->f[m & 14]); WR32(a + 4, S->f[(m & 14) + 1]); }
OP(fmov_ld_rm) { if (SZ_) ld64(c, N_, S->r[M_]); else S->f[N_] = RD32(S->r[M_]); }
OP(fmov_ld_rmp) { u32 n = N_, m = M_; if (SZ_) { ld64(c, n, S->r[m]); S->r[m] += 8; } else { S->f[n] = RD32(S->r[m]); S->r[m] += 4; } }
OP(fmov_ld_r0rm) { if (SZ_) ld64(c, N_, S->r[0] + S->r[M_]); else S->f[N_] = RD32(S->r[0] + S->r[M_]); }
OP(fmov_st_rn) { if (SZ_) st64(c, M_, S->r[N_]); else WR32(S->r[N_], S->f[M_]); }
OP(fmov_st_mrn) { u32 n = N_, m = M_, sz = SZ_ ? 8u : 4u; u32 a = S->r[n] - sz; if (SZ_) st64(c, m, a); else WR32(a, S->f[m]); S->r[n] = a; }
OP(fmov_st_r0rn) { if (SZ_) st64(c, M_, S->r[0] + S->r[N_]); else WR32(S->r[0] + S->r[N_], S->f[M_]); }
static void fmov_disp12(CPU *c, u32 op, u32 w, u32 pc, int store) {
    u32 n = N_, m = M_, d = w & 0xFFF; (void)pc;
    if (store) { if (SZ_) st64(c, m, S->r[n] + d * 8); else WR32(S->r[n] + d * 4, S->f[m]); }
    else { if (SZ_) ld64(c, n, S->r[m] + d * 8); else S->f[n] = RD32(S->r[m] + d * 4); }
}
OP(fsts_) { S->f[N_] = S->fpul; }
OP(flds_) { S->fpul = S->f[N_]; }
OP(fldi0_) { S->f[N_] = 0; }
OP(fldi1_) { S->f[N_] = 0x3F800000u; }

/* ------------------------------------------------------------------ decode table */
/* br: 1 = a branch (illegal in a delay slot); 2 = a 32-bit instruction (also illegal there) */
typedef struct { const char *pat; op_fn fn; int br; } Pat;
static const Pat PATTERNS[] = {
    /* SH-2A 32-bit: first word patterns */
    {"0000nnnniiii0000", movi20, 2}, {"0000nnnniiii0001", movi20s, 2},
    {"0011nnnnmmmm0001", op3001, 2}, {"0011nnnniiii1001", op3009, 2},
    /* SH-2A 16-bit additions */
    {"0000nnnn00111001", movrt, 0}, {"0000000001101000", nott, 0}, {"0000nnnn10000011", pref, 0},
    {"0000000001011011", resbank, 0}, {"0000000001101011", rtsn, 1}, {"0000mmmm01111011", rtvn, 1},
    {"0000nnnn01001010", sts_tbr, 0}, {"0100mmmm01001010", lds_tbr, 0},
    {"0100mmmm01001011", jsrn, 1}, {"10000011dddddddd", jsrn_tbr, 1},
    {"0100mmmm11100101", ldbank, 0}, {"0100nnnn11100001", stbank, 0},
    {"0100nnnn10001011", st1_r0_rnp, 0}, {"0100nnnn10011011", st2_r0_rnp, 0}, {"0100nnnn10101011", st4_r0_rnp, 0},
    {"0100mmmm11001011", ld1_mrm_r0, 0}, {"0100mmmm11011011", ld2_mrm_r0, 0}, {"0100mmmm11101011", ld4_mrm_r0, 0},
    {"0100nnnn10010001", clips_b, 0}, {"0100nnnn10010101", clips_w, 0},
    {"0100nnnn10000001", clipu_b, 0}, {"0100nnnn10000101", clipu_w, 0},
    {"0100nnnn10010100", divs, 0}, {"0100nnnn10000100", divu, 0}, {"0100nnnn10000000", mulr, 0},
    {"0100mmmm11110000", movmu_push, 0}, {"0100nnnn11110100", movmu_pop, 0},
    {"0100mmmm11110001", movml_push, 0}, {"0100nnnn11110101", movml_pop, 0},
    {"0100nnnnmmmm1100", shad, 0}, {"0100nnnnmmmm1101", shld, 0},
    {"10000110nnnniiii", bclr_set_r, 0}, {"10000111nnnniiii", bst_ld_r, 0},
    {"1111nnnn01101101", fsqrt_, 0}, {"1111nnnn10101101", fcnvsd, 0}, {"1111mmmm10111101", fcnvds, 0},
    {"1111001111111101", fschg, 0},
    /* SH-2 / SH-2E */
    {"0000nnnn00000010", sts_sr, 0}, {"0000nnnn00010010", sts_gbr, 0}, {"0000nnnn00100010", sts_vbr, 0},
    {"0000mmmm00000011", bsrf, 1}, {"0000mmmm00100011", braf, 1},
    {"0000nnnnmmmm0100", st1_r0rn, 0}, {"0000nnnnmmmm0101", st2_r0rn, 0},
    {"0000nnnnmmmm0110", st4_r0rn, 0}, {"0000nnnnmmmm0111", mull, 0},
    {"0000000000001000", clrt, 0}, {"0000000000011000", sett, 0}, {"0000000000101000", clrmac, 0},
    {"0000000000001001", nop, 0}, {"0000000000011001", div0u, 0}, {"0000nnnn00101001", movt, 0},
    {"0000nnnn00001010", sts_mach, 0}, {"0000nnnn00011010", sts_macl, 0},
    {"0000nnnn00101010", sts_pr, 0}, {"0000nnnn01011010", sts_fpul, 0}, {"0000nnnn01101010", sts_fpscr, 0},
    {"0000000000001011", rts, 1}, {"0000000000011011", sleep_, 0}, {"0000000000101011", rte, 1},
    {"0000nnnnmmmm1100", ld1_r0rm, 0}, {"0000nnnnmmmm1101", ld2_r0rm, 0},
    {"0000nnnnmmmm1110", ld4_r0rm, 0}, {"0000nnnnmmmm1111", macl_, 0},
    {"0001nnnnmmmmdddd", st4_drn, 0},
    {"0010nnnnmmmm0000", st1_rn, 0}, {"0010nnnnmmmm0001", st2_rn, 0},
    {"0010nnnnmmmm0010", st4_rn, 0}, {"0010nnnnmmmm0100", st1_mrn, 0},
    {"0010nnnnmmmm0101", st2_mrn, 0}, {"0010nnnnmmmm0110", st4_mrn, 0},
    {"0010nnnnmmmm0111", div0s, 0}, {"0010nnnnmmmm1000", tst, 0}, {"0010nnnnmmmm1001", and_, 0},
    {"0010nnnnmmmm1010", xor_, 0}, {"0010nnnnmmmm1011", or_, 0}, {"0010nnnnmmmm1100", cmp_str, 0},
    {"0010nnnnmmmm1101", xtrct, 0}, {"0010nnnnmmmm1110", muluw, 0}, {"0010nnnnmmmm1111", mulsw, 0},
    {"0011nnnnmmmm0000", cmp_eq, 0}, {"0011nnnnmmmm0010", cmp_hs, 0},
    {"0011nnnnmmmm0011", cmp_ge, 0}, {"0011nnnnmmmm0100", div1, 0},
    {"0011nnnnmmmm0101", dmulu, 0}, {"0011nnnnmmmm0110", cmp_hi, 0},
    {"0011nnnnmmmm0111", cmp_gt, 0}, {"0011nnnnmmmm1000", sub, 0},
    {"0011nnnnmmmm1010", subc, 0}, {"0011nnnnmmmm1011", subv, 0},
    {"0011nnnnmmmm1100", add, 0}, {"0011nnnnmmmm1101", dmuls, 0},
    {"0011nnnnmmmm1110", addc, 0}, {"0011nnnnmmmm1111", addv, 0},
    {"0100nnnn00000000", shll, 0}, {"0100nnnn00000001", shlr, 0},
    {"0100nnnn00000010", stsl_mach, 0}, {"0100nnnn00000011", stsl_sr, 0},
    {"0100nnnn00000100", rotl, 0}, {"0100nnnn00000101", rotr, 0},
    {"0100mmmm00000110", ldsl_mach, 0}, {"0100mmmm00000111", ldsl_sr, 0},
    {"0100nnnn00001000", shll2, 0}, {"0100nnnn00001001", shlr2, 0},
    {"0100mmmm00001010", lds_mach, 0}, {"0100nnnn00001011", jsr, 1},
    {"0100mmmm00001110", lds_sr, 0}, {"0100nnnnmmmm1111", macw_, 0},
    {"0100nnnn00010000", dt, 0}, {"0100nnnn00010001", cmppz, 0},
    {"0100nnnn00010010", stsl_macl, 0}, {"0100nnnn00010011", stsl_gbr, 0},
    {"0100nnnn00010101", cmppl, 0}, {"0100mmmm00010110", ldsl_macl, 0},
    {"0100mmmm00010111", ldsl_gbr, 0}, {"0100nnnn00011000", shll8, 0},
    {"0100nnnn00011001", shlr8, 0}, {"0100mmmm00011010", lds_macl, 0},
    {"0100nnnn00011011", tas, 0}, {"0100mmmm00011110", lds_gbr, 0},
    {"0100nnnn00100000", shll, 0}, {"0100nnnn00100001", shar, 0},
    {"0100nnnn00100010", stsl_pr, 0}, {"0100nnnn00100011", stsl_vbr, 0},
    {"0100nnnn00100100", rotcl, 0}, {"0100nnnn00100101", rotcr, 0},
    {"0100mmmm00100110", ldsl_pr, 0}, {"0100mmmm00100111", ldsl_vbr, 0},
    {"0100nnnn00101000", shll16, 0}, {"0100nnnn00101001", shlr16, 0},
    {"0100mmmm00101010", lds_pr, 0}, {"0100nnnn00101011", jmp, 1},
    {"0100mmmm00101110", lds_vbr, 0},
    {"0100nnnn01010010", stsl_fpul, 0}, {"0100nnnn01100010", stsl_fpscr, 0},
    {"0100mmmm01010110", ldsl_fpul, 0}, {"0100mmmm01100110", ldsl_fpscr, 0},
    {"0100mmmm01011010", lds_fpul, 0}, {"0100mmmm01101010", lds_fpscr, 0},
    {"0101nnnnmmmmdddd", ld4_drm, 0},
    {"0110nnnnmmmm0000", ld1_rm, 0}, {"0110nnnnmmmm0001", ld2_rm, 0},
    {"0110nnnnmmmm0010", ld4_rm, 0}, {"0110nnnnmmmm0011", mov_rr, 0},
    {"0110nnnnmmmm0100", ld1_rmp, 0}, {"0110nnnnmmmm0101", ld2_rmp, 0},
    {"0110nnnnmmmm0110", ld4_rmp, 0}, {"0110nnnnmmmm0111", not_, 0},
    {"0110nnnnmmmm1000", swapb, 0}, {"0110nnnnmmmm1001", swapw, 0},
    {"0110nnnnmmmm1010", negc, 0}, {"0110nnnnmmmm1011", neg, 0},
    {"0110nnnnmmmm1100", extu_b, 0}, {"0110nnnnmmmm1101", extu_w, 0},
    {"0110nnnnmmmm1110", exts_b, 0}, {"0110nnnnmmmm1111", exts_w, 0},
    {"0111nnnniiiiiiii", addi, 0},
    {"10000000nnnndddd", st1_r0_drn, 0}, {"10000001nnnndddd", st2_r0_drn, 0},
    {"10000100mmmmdddd", ld1_drm_r0, 0}, {"10000101mmmmdddd", ld2_drm_r0, 0},
    {"10001000iiiiiiii", cmpeq_i, 0}, {"10001001dddddddd", bt, 1},
    {"10001011dddddddd", bf, 1}, {"10001101dddddddd", bts, 1}, {"10001111dddddddd", bfs, 1},
    {"1001nnnndddddddd", movw_pc, 0}, {"1010dddddddddddd", bra, 1},
    {"1011dddddddddddd", bsr, 1},
    {"11000000dddddddd", st1_gbr, 0}, {"11000001dddddddd", st2_gbr, 0},
    {"11000010dddddddd", st4_gbr, 0}, {"11000011iiiiiiii", trapa, 1},
    {"11000100dddddddd", ld1_gbr, 0}, {"11000101dddddddd", ld2_gbr, 0},
    {"11000110dddddddd", ld4_gbr, 0}, {"11000111dddddddd", mova, 0},
    {"11001000iiiiiiii", tst_i, 0}, {"11001001iiiiiiii", and_i, 0},
    {"11001010iiiiiiii", xor_i, 0}, {"11001011iiiiiiii", or_i, 0},
    {"11001100iiiiiiii", tstb_gbr, 0}, {"11001101iiiiiiii", andb_gbr, 0},
    {"11001110iiiiiiii", xorb_gbr, 0}, {"11001111iiiiiiii", orb_gbr, 0},
    {"1101nnnndddddddd", movl_pc, 0}, {"1110nnnniiiiiiii", mov_i, 0},
    {"1111nnnnmmmm0000", fadd_, 0}, {"1111nnnnmmmm0001", fsub_, 0},
    {"1111nnnnmmmm0010", fmul_, 0}, {"1111nnnnmmmm0011", fdiv_, 0},
    {"1111nnnnmmmm0100", fcmp_eq, 0}, {"1111nnnnmmmm0101", fcmp_gt, 0},
    {"1111nnnnmmmm0110", fmov_ld_r0rm, 0}, {"1111nnnnmmmm0111", fmov_st_r0rn, 0},
    {"1111nnnnmmmm1000", fmov_ld_rm, 0}, {"1111nnnnmmmm1001", fmov_ld_rmp, 0},
    {"1111nnnnmmmm1010", fmov_st_rn, 0}, {"1111nnnnmmmm1011", fmov_st_mrn, 0},
    {"1111nnnnmmmm1100", fmov_, 0},
    {"1111nnnn00001101", fsts_, 0}, {"1111mmmm00011101", flds_, 0},
    {"1111nnnn00101101", float_, 0}, {"1111mmmm00111101", ftrc_, 0},
    {"1111nnnn01001101", fneg_, 0}, {"1111nnnn01011101", fabs_, 0},
    {"1111nnnn10001101", fldi0_, 0}, {"1111nnnn10011101", fldi1_, 0},
    {"1111nnnnmmmm1110", fmac_, 0},
};
static op_fn TAB[65536];
static u8 BR[65536];
static int table_err = 0;

/* The SH-2A patterns come first and win: a later pattern only fills opcodes still free
   (e.g. 0000nnnniiii0000 MOVI20 and the 0000nnnn00xx0010-style SH-2 forms do not overlap,
   but 0000nnnn00111001 MOVRT and 0000nnnniiii1001-type patterns must not be overwritten). */
static void build_fast(void);
static void build_table(void) {
    static int built = 0; size_t i;
    if (built) return;
    for (i = 0; i < sizeof PATTERNS / sizeof PATTERNS[0]; i++) {
        const char *p = PATTERNS[i].pat; u32 fixed = 0, k; int free_[16], nf = 0, j;
        for (j = 0; j < 16; j++) {
            if (p[j] == '0' || p[j] == '1') { if (p[j] == '1') fixed |= 1u << (15 - j); }
            else free_[nf++] = 15 - j;
        }
        for (k = 0; k < (1u << nf); k++) {
            u32 op = fixed;
            for (j = 0; j < nf; j++) if ((k >> j) & 1) op |= 1u << free_[j];
            if (TAB[op]) { table_err++; continue; }
            TAB[op] = PATTERNS[i].fn; BR[op] = (u8)PATTERNS[i].br;
        }
    }
    build_fast();
    built = 1;
}

/* ------------------------------------------------------------------ run */
static void step(CPU *c) {
    u32 pc, op, target; int in_slot; op_fn fn;
    if (S->halted) { S->icount++; return; }
    pc = S->pc;
    op = fetch(c, pc);
    fn = TAB[op];
    c->cur_pc = pc;
    if (c->mp && pc < FLASH_END) c->mp->xc[pc >> 1]++;
    if (c->rl) {
        u32 k;
        for (k = 0; k < c->rl_nr; k++) if (pc >= c->rl_rng[k][0] && pc < c->rl_rng[k][1]) break;
        if (k < c->rl_nr) {
            if (c->rl_n < c->rl_cap) {
                u32 *q = c->rl + RL_WORDS * c->rl_n;
                q[0] = pc; q[1] = op; memcpy(q + 2, S->r, 64); q[18] = S->fpul; memcpy(q + 19, S->f, 64);
                q[35] = S->sr; q[36] = c->tr_n;
            }
            c->rl_n++;
        }
    }
    in_slot = (int)S->in_slot; target = S->slot;
    if (in_slot && BR[op]) {                  /* branch or 32-bit instruction in a delay slot */
        S->in_slot = 0; exception(c, 6, S->slot_pc, -1); S->icount++; return;
    }
    S->pc = pc + 2;
    if (!fn) {
        S->in_slot = 0; S->unknown_ops++;
        exception(c, in_slot ? 6 : 4, in_slot ? S->slot_pc : pc, -1); S->icount++; return;
    }
    fn(c, op, pc);
    S->icount++;
    if (in_slot) { S->in_slot = 0; S->pc = target; }
}

/* ------------------------------------------------------------------ fast run loop */
/* run_n(c, n) runs exactly n instructions, or fewer when something sets c->stop (a peripheral
   handler called from rd_ / wr): it then returns after the instruction that made the access.
   The caller clears c->stop.

   On x64, with no trace / reglog / maps on, instructions run in small handlers that jump to one
   another (tail calls). They hold pc and the instructions left in registers and do only the plain
   cases: code in flash, data in flash or RAM, no exception, no NaN / infinity. A handler checks all
   that before it changes anything; otherwise it goes to f_step, which writes S->pc and S->icount
   and runs the instruction with step(). So every bus access, exception and rare case happens in
   step(), with State exact. Nothing decoded is kept: the opcode is read from flash each time.
   /std:clatest makes the compiler refuse to build if a jump would become a call. */
static void run_slow(CPU *c, u64 n) { while (n-- && !c->stop) step(c); }

#if defined(_MSC_VER) && defined(_M_X64)
#if defined(__STDC_VERSION__) && __STDC_VERSION__ > 201710L
#define JUMP [[msvc::musttail]] return
#else
#define JUMP return
#endif
typedef int (*fast_fn)(CPU *c, u32 op, u32 pc, u64 left);     /* left: instructions to run, this one included */
#define FH(name) static int name(CPU *c, u32 op, u32 pc, u64 left)
static u8 IDX[65536];
static fast_fn FN[256], FS[256];          /* by IDX[op]: the handler, and the one for a delay slot */
static __forceinline u32 op_at(CPU *c, u32 a) { return _byteswap_ushort(*(const u16 *)(c->flash + a)); }

FH(f_step) {
    for (;;) {
        S->pc = pc; S->icount = c->iend - left;
        step(c);
        left--; c->iend = S->icount + left; pc = S->pc;
        if (!left || c->stop || c->mp || c->tr || c->rl) return 0;
        if (S->halted) { S->icount += left; return 0; }       /* asleep: step() only counts */
        if (pc < FLASH_END - 1) break;
    }
    op = op_at(c, pc);
    if (S->in_slot) JUMP FS[IDX[op]](c, op, pc, left);
    JUMP FN[IDX[op]](c, op, pc, left);
}
#define SLOW JUMP f_step(c, op, pc, left)
#define GO(tab, newpc) do { u32 np_ = (newpc);  /* the usual way first: it then has no taken branch */ \
    if (--left) { \
        if (np_ < FLASH_END - 1) { op = op_at(c, np_); JUMP tab[IDX[op]](c, op, np_, left); } \
        JUMP f_step(c, op, np_, left); \
    } \
    S->pc = np_; S->icount = c->iend; return 0; } while (0)
#define NEXT(newpc) GO(FN, newpc)
#define SNEXT do { S->in_slot = 0; NEXT(S->slot); } while (0)
#define DELAYED(target) do { S->slot = (target); S->in_slot = 1; S->slot_pc = pc; GO(FS, pc + 2); } while (0)
/* a handler and its delay-slot form */
#define BOTH(name, ...) FH(f_##name) { __VA_ARGS__ NEXT(pc + 2); } FH(s_##name) { __VA_ARGS__ SNEXT; }
#define PURE(name) BOTH(name, name(c, op, pc);)

/* after a compare: a BT or BF that follows runs right here (counted as its own instruction), one jump less */
#define CNEXT do { if (left > 1 && pc + 2 < FLASH_END - 1) { u32 o2_ = op_at(c, pc + 2); \
        if ((o2_ & 0xFD00u) == 0x8900u) { \
            left--; pc += 2; op = o2_; \
            if (T_ != ((op >> 9) & 1)) NEXT(pc + 4 + D8); \
            NEXT(pc + 2); \
        } } \
    NEXT(pc + 2); } while (0)
#define BOTHC(name, ...) FH(f_##name) { __VA_ARGS__ CNEXT; } FH(s_##name) { __VA_ARGS__ SNEXT; }
#define COMP(name) BOTHC(name, name(c, op, pc);)

static __forceinline u8 *wptr(CPU *c, u32 a, u32 n) { a -= RAM0; return a <= RAMN - n ? c->ram + a : 0; }
static __forceinline u8 *rptr(CPU *c, u32 a, u32 n) {
    if (a - RAM0 <= RAMN - n) return c->ram + (a - RAM0);
    return a <= FLASH_END - n ? c->flash + a : 0;
}
static __forceinline u32 get(const u8 *p, int n) {
    return n == 1 ? p[0] : n == 2 ? _byteswap_ushort(*(const u16 *)p) : _byteswap_ulong(*(const u32 *)p);
}
static __forceinline void put(u8 *p, int n, u32 v) {
    if (n == 1) p[0] = (u8)v; else if (n == 2) *(u16 *)p = _byteswap_ushort((u16)v); else *(u32 *)p = _byteswap_ulong(v);
}
#define LD(v, a, n) u32 v; { u32 a_ = (a); \
    if (a_ - RAM0 <= RAMN - n) v = get(c->ram + (a_ - RAM0), n); \
    else if (a_ <= FLASH_END - n) v = get(c->flash + a_, n); else SLOW; }
#define ST(a, n, v) { u32 a_ = (a) - RAM0; if (a_ <= RAMN - n) put(c->ram + a_, n, (v)); else SLOW; }

PURE(mov_rr) PURE(mov_i) PURE(movrt) PURE(nott) PURE(pref) PURE(bclr_set_r) PURE(bst_ld_r)
PURE(add) PURE(addi) PURE(addc) PURE(addv) PURE(sub) PURE(subc) PURE(subv) PURE(neg) PURE(negc)
COMP(cmp_eq) COMP(cmp_hs) COMP(cmp_ge) COMP(cmp_hi) COMP(cmp_gt) COMP(cmp_str) COMP(cmpeq_i) COMP(cmppz)
COMP(cmppl) COMP(dt) PURE(exts_b) PURE(exts_w) PURE(extu_b) PURE(extu_w) PURE(mull) PURE(mulr) PURE(mulsw)
PURE(muluw) PURE(dmuls) PURE(dmulu) PURE(clips_b) PURE(clips_w) PURE(clipu_b) PURE(clipu_w) PURE(div0s)
PURE(div0u) PURE(div1) PURE(and_) PURE(or_) PURE(xor_) PURE(not_) COMP(tst) PURE(and_i) PURE(or_i)
PURE(xor_i) COMP(tst_i) PURE(swapb) PURE(swapw) PURE(xtrct) PURE(shll) PURE(shlr) PURE(shar) PURE(rotl)
PURE(rotr) PURE(rotcl) PURE(rotcr) PURE(shll2) PURE(shlr2) PURE(shll8) PURE(shlr8) PURE(shll16) PURE(shlr16)
PURE(shad) PURE(shld) PURE(nop) PURE(clrt) PURE(sett) PURE(clrmac) PURE(movt)
PURE(fschg) PURE(fmov_) PURE(fneg_) PURE(fabs_) PURE(fsts_) PURE(flds_) PURE(fldi0_) PURE(fldi1_)
#define FSYS(nm, id) PURE(sts_##nm) PURE(lds_##nm) \
BOTH(stsl_##nm, u32 n = N_; u32 a = S->r[n] - 4; ST(a, 4, *regp(c, id)) S->r[n] = a;) \
BOTH(ldsl_##nm, u32 n = N_; LD(v, S->r[n], 4) S->r[n] += 4; wrreg(c, id, v);)
FSYS(sr, R_SR) FSYS(gbr, R_GBR) FSYS(vbr, R_VBR) FSYS(mach, R_MACH) FSYS(macl, R_MACL)
FSYS(pr, R_PR) FSYS(fpul, R_FPUL) FSYS(fpscr, R_FPSCR) FSYS(tbr, R_TBR)

/* pc-relative (in a slot the base differs and is counted: left to step) */
FH(f_movw_pc) { LD(v, pc + 4 + (op & 0xFF) * 2, 2) S->r[N_] = (u32)(s32)(s16)v; NEXT(pc + 2); }
FH(f_movl_pc) { LD(v, ((pc + 4) & ~3u) + (op & 0xFF) * 4, 4) S->r[N_] = v; NEXT(pc + 2); }
FH(f_mova) { S->r[0] = ((pc + 4) & ~3u) + (op & 0xFF) * 4; NEXT(pc + 2); }

#define FMEM(sz) \
BOTH(ld##sz##_rm, LD(v, S->r[M_], sz) S->r[N_] = ext(v, sz);) \
BOTH(ld##sz##_rmp, u32 n = N_; u32 m = M_; LD(v, S->r[m], sz) S->r[m] += sz; S->r[n] = ext(v, sz);) \
BOTH(ld##sz##_r0rm, LD(v, S->r[0] + S->r[M_], sz) S->r[N_] = ext(v, sz);) \
BOTH(ld##sz##_drm, LD(v, S->r[M_] + (op & 0xF) * sz, sz) S->r[N_] = ext(v, sz);) \
BOTH(ld##sz##_drm_r0, LD(v, S->r[M_] + (op & 0xF) * sz, sz) S->r[0] = ext(v, sz);) \
BOTH(ld##sz##_gbr, LD(v, S->gbr + (op & 0xFF) * sz, sz) S->r[0] = ext(v, sz);) \
BOTH(ld##sz##_mrm_r0, u32 m = N_; LD(v, S->r[m] - sz, sz) S->r[m] -= sz; S->r[0] = ext(v, sz);) \
BOTH(st##sz##_rn, ST(S->r[N_], sz, S->r[M_])) \
BOTH(st##sz##_mrn, u32 n = N_; u32 a = S->r[n] - sz; ST(a, sz, S->r[M_]) S->r[n] = a;) \
BOTH(st##sz##_r0rn, ST(S->r[0] + S->r[N_], sz, S->r[M_])) \
BOTH(st##sz##_drn, ST(S->r[N_] + (op & 0xF) * sz, sz, S->r[M_])) \
BOTH(st##sz##_r0_drn, ST(S->r[M_] + (op & 0xF) * sz, sz, S->r[0])) \
BOTH(st##sz##_gbr, ST(S->gbr + (op & 0xFF) * sz, sz, S->r[0])) \
BOTH(st##sz##_r0_rnp, u32 n = N_; ST(S->r[n], sz, S->r[0]) S->r[n] += sz;)
FMEM(1) FMEM(2) FMEM(4)
BOTH(tstb_gbr, LD(v, S->gbr + S->r[0], 1) SET_T((v & op & 0xFF) == 0);)
#define FRMW(name, expr) BOTH(name, u8 *p = wptr(c, S->gbr + S->r[0], 1); if (!p) SLOW; { u32 v = *p; *p = (u8)(expr); })
FRMW(andb_gbr, v & op) FRMW(orb_gbr, v | op) FRMW(xorb_gbr, v ^ op)

/* 32-bit instructions (never in a slot) */
#define WORD2 u32 w; if (pc + 2 >= FLASH_END - 1) SLOW; w = op_at(c, pc + 2);
FH(f_movi20) { WORD2 w |= (op & 0xF0) << 12; S->r[N_] = (u32)(((s32)(w << 12)) >> 12); NEXT(pc + 4); }
FH(f_movi20s) { WORD2 w |= (op & 0xF0) << 12; S->r[N_] = (u32)(((s32)(w << 12)) >> 4); NEXT(pc + 4); }
FH(f_op3001) {
    WORD2
    switch (w >> 12) {
    case 0x0: ST(S->r[N_] + (w & 0xFFF), 1, S->r[M_]) break;
    case 0x1: ST(S->r[N_] + (w & 0xFFF) * 2, 2, S->r[M_]) break;
    case 0x2: ST(S->r[N_] + (w & 0xFFF) * 4, 4, S->r[M_]) break;
    case 0x3: if (SZ_) SLOW; ST(S->r[N_] + (w & 0xFFF) * 4, 4, S->f[M_]) break;
    case 0x4: { LD(v, S->r[M_] + (w & 0xFFF), 1) S->r[N_] = ext(v, 1); break; }
    case 0x5: { LD(v, S->r[M_] + (w & 0xFFF) * 2, 2) S->r[N_] = ext(v, 2); break; }
    case 0x6: { LD(v, S->r[M_] + (w & 0xFFF) * 4, 4) S->r[N_] = v; break; }
    case 0x7: { if (SZ_) SLOW; { LD(v, S->r[M_] + (w & 0xFFF) * 4, 4) S->f[N_] = v; } break; }
    case 0x8: { LD(v, S->r[M_] + (w & 0xFFF), 1) S->r[N_] = v; break; }
    case 0x9: { LD(v, S->r[M_] + (w & 0xFFF) * 2, 2) S->r[N_] = v; break; }
    default: SLOW;
    }
    NEXT(pc + 4);
}
FH(f_op3009) {
    u32 a, b, k; u8 *p; WORD2
    a = S->r[N_] + (w & 0xFFF); b = (op >> 4) & 7; k = w >> 12;
    if (op & 0x80) SLOW;
    if (k <= 2) {
        if (!(p = wptr(c, a, 1))) SLOW;
        if (k == 1 || (k == 2 && T_)) *p |= (u8)(1u << b); else *p &= (u8)~(1u << b);
    } else {
        u32 bit;
        if (!(p = rptr(c, a, 1))) SLOW;
        bit = (*p >> b) & 1;
        switch (k) {
        case 0x3: SET_T(bit); break;
        case 0x4: SET_T(T_ & bit); break;
        case 0x5: SET_T(T_ | bit); break;
        case 0x6: SET_T(T_ ^ bit); break;
        case 0xB: SET_T(!bit); break;
        case 0xC: SET_T(T_ & !bit); break;
        case 0xD: SET_T(T_ | !bit); break;
        default: SLOW;
        }
    }
    NEXT(pc + 4);
}

/* multiple registers: only when the whole block is in RAM */
BOTH(movml_push, int i; int m = (int)N_; u32 k = 4u * (m + 1); u8 *p = wptr(c, S->r[15] - k, k); if (!p) SLOW;
    for (i = 0; i <= m; i++) put(p + 4 * i, 4, i == 15 ? S->pr : S->r[i]); S->r[15] -= k;)
BOTH(movml_pop, int i; int n = (int)N_; u32 k = 4u * (n + 1); u8 *p = wptr(c, S->r[15], k); if (!p) SLOW;
    for (i = 0; i <= n; i++) { u32 v = get(p + 4 * i, 4); if (i == 15) S->pr = v; else S->r[i] = v; } S->r[15] += k;)
BOTH(movmu_push, int i; int m = (int)N_; u32 k = 4u * (16 - m); u8 *p = wptr(c, S->r[15] - k, k); if (!p) SLOW;
    for (i = m; i <= 14; i++) put(p + 4 * (i - m), 4, S->r[i]); put(p + k - 4, 4, S->pr); S->r[15] -= k;)
BOTH(movmu_pop, int i; int n = (int)N_; u32 k = 4u * (16 - n); u8 *p = wptr(c, S->r[15], k); if (!p) SLOW;
    for (i = n; i <= 14; i++) S->r[i] = get(p + 4 * (i - n), 4); S->pr = get(p + k - 4, 4); S->r[15] += k;)

BOTH(divs, u32 n = N_; s32 d = (s32)S->r[0]; s32 x = (s32)S->r[n];
    if (d == 0 || (d == -1 && x == (s32)0x80000000)) SLOW; S->r[n] = (u32)(x / d);)
BOTH(divu, u32 n = N_; if (S->r[0] == 0) SLOW; S->r[n] /= S->r[0];)

/* branches (illegal in a slot: step raises the exception) */
FH(f_bt) { if (T_) NEXT(pc + 4 + D8); NEXT(pc + 2); }
FH(f_bf) { if (!T_) NEXT(pc + 4 + D8); NEXT(pc + 2); }
FH(f_bts) { if (T_) DELAYED(pc + 4 + D8); NEXT(pc + 2); }
FH(f_bfs) { if (!T_) DELAYED(pc + 4 + D8); NEXT(pc + 2); }
FH(f_bra) { DELAYED(pc + 4 + D12); }
FH(f_bsr) { S->pr = pc + 4; DELAYED(pc + 4 + D12); }
FH(f_braf) { DELAYED(pc + 4 + S->r[N_]); }
FH(f_bsrf) { S->pr = pc + 4; DELAYED(pc + 4 + S->r[N_]); }
FH(f_jmp) { DELAYED(S->r[N_]); }
FH(f_jsr) { S->pr = pc + 4; DELAYED(S->r[N_]); }
FH(f_rts) { DELAYED(S->pr); }
FH(f_jsrn) { S->pr = pc + 2; NEXT(S->r[N_]); }
FH(f_jsrn_tbr) { LD(v, S->tbr + (op & 0xFF) * 4, 4) S->pr = pc + 2; NEXT(v); }
FH(f_rtsn) { NEXT(S->pr); }
FH(f_rtvn) { S->r[0] = S->r[N_]; NEXT(S->pr); }

/* FPU, single precision, no NaN or infinity among the operands. The host stays in round to nearest
   (run_n checks it): v is the double result rounded to nearest. For RM = nearest, (float)v is what
   to_s gives. For RM = zero the answer is the exact result cut to 24 bits. Cutting v gives the same
   unless v rounded up onto a 24-bit value; then its low 29 bits are zero and v is not exact. That
   cannot happen for a product (exact), a quotient or a root of 24-bit values (never that close to a
   24-bit value without being one); for a sum the rounding error is computed. */
#define EXPS 0x7F800000u
#define SPECIAL(x) (((x) & EXPS) == EXPS)
static __forceinline double fval(u32 x) { float f; if (!(x & EXPS)) x &= 0x80000000u; memcpy(&f, &x, 4); return (double)f; }
static __forceinline int fin_s(CPU *c, double v, int exact, u32 *out) {
    if ((S->fpscr & 3) != 1) {
        float f = (float)v; u32 x; memcpy(&x, &f, 4);
        if (!(x & EXPS)) x &= 0x80000000u;
        *out = x; return 1;
    } else {
        u64 u, m; u32 s; memcpy(&u, &v, 8); s = (u32)(u >> 32) & 0x80000000u; m = u & 0x7FFFFFFFFFFFFFFFull;
        if (!m) { *out = s; return exact; }
        if (!exact && !(u & 0x1FFFFFFFu)) return 0;
        if (m - (897ull << 52) >= (254ull << 52)) return 0;      /* outside the normal singles */
        *out = s | (u32)((m - (896ull << 52)) >> 29); return 1;
    }
}
static __forceinline int sum_exact(double a, double b, double v) { double t = v - a; return (a - (v - t)) + (b - t) == 0.0; }
#define FDONE(n, val) S->fpscr &= ~C_ALL; S->trap = 0; S->f[n] = (val);
#define FBIN(name, bad, expr, ex) BOTH(name, u32 n = N_; u32 x = S->f[n]; u32 y = S->f[M_]; u32 z; double a; double b; double v; \
    if (PR_ || SPECIAL(x) || SPECIAL(y) || (bad)) SLOW; \
    a = fval(x); b = fval(y); v = expr; if (!fin_s(c, v, (ex), &z)) SLOW; FDONE(n, z))
FBIN(fadd_, 0, a + b, sum_exact(a, b, v))
FBIN(fsub_, 0, a - b, sum_exact(a, -b, v))
FBIN(fmul_, 0, a * b, 1)
FBIN(fdiv_, !(y & EXPS), a / b, 1)
BOTH(fmac_, u32 n = N_; u32 x = S->f[0]; u32 y = S->f[M_]; u32 w = S->f[n]; u32 z; double a; double b; double v;
    if (SPECIAL(x) || SPECIAL(y) || SPECIAL(w)) SLOW;
    a = fval(x) * fval(y); b = fval(w); v = a + b; if (!fin_s(c, v, sum_exact(a, b, v), &z)) SLOW; FDONE(n, z))
BOTH(fsqrt_, u32 n = N_; u32 x = S->f[n]; u32 z;
    if (PR_ || SPECIAL(x) || (x >> 31) || !(x & EXPS)) SLOW;
    if (!fin_s(c, _mm_cvtsd_f64(_mm_sqrt_pd(_mm_set_sd(fval(x)))), 1, &z)) SLOW; FDONE(n, z))
#define FCMP(name, rel) BOTHC(name, u32 x = S->f[N_]; u32 y = S->f[M_]; \
    if (PR_ || SPECIAL(x) || SPECIAL(y)) SLOW; \
    S->fpscr &= ~C_ALL; S->trap = 0; SET_T(fval(x) rel fval(y));)
FCMP(fcmp_eq, ==) FCMP(fcmp_gt, >)
BOTH(ftrc_, u32 x = S->f[N_]; if (PR_ || (x & 0x7FFFFFFFu) >= 0x4F000000u) SLOW;
    S->fpscr &= ~C_ALL; S->trap = 0; S->fpul = (u32)(s32)fval(x);)
BOTH(float_, u32 z; if (PR_ || !fin_s(c, (double)(s32)S->fpul, 1, &z)) SLOW; FDONE(N_, z))
BOTH(fmov_ld_rm, if (SZ_) SLOW; { LD(v, S->r[M_], 4) S->f[N_] = v; })
BOTH(fmov_ld_rmp, u32 m = M_; if (SZ_) SLOW; { LD(v, S->r[m], 4) S->f[N_] = v; S->r[m] += 4; })
BOTH(fmov_ld_r0rm, if (SZ_) SLOW; { LD(v, S->r[0] + S->r[M_], 4) S->f[N_] = v; })
BOTH(fmov_st_rn, if (SZ_) SLOW; ST(S->r[N_], 4, S->f[M_]))
BOTH(fmov_st_mrn, u32 n = N_; u32 a = S->r[n] - 4; if (SZ_) SLOW; ST(a, 4, S->f[M_]) S->r[n] = a;)
BOTH(fmov_st_r0rn, if (SZ_) SLOW; ST(S->r[0] + S->r[N_], 4, S->f[M_]))

#define E2(n) {n, f_##n, s_##n},
#define E1(n) {n, f_##n, f_step},
#define EMEM(sz) E2(ld##sz##_rm) E2(ld##sz##_rmp) E2(ld##sz##_r0rm) E2(ld##sz##_drm) E2(ld##sz##_drm_r0) E2(ld##sz##_gbr) \
    E2(ld##sz##_mrm_r0) E2(st##sz##_rn) E2(st##sz##_mrn) E2(st##sz##_r0rn) E2(st##sz##_drn) E2(st##sz##_r0_drn) \
    E2(st##sz##_gbr) E2(st##sz##_r0_rnp)
#define ESYS(nm) E2(sts_##nm) E2(stsl_##nm) E2(lds_##nm) E2(ldsl_##nm)
static const struct { op_fn op; fast_fn fn, slot; } FAST[] = {
    E2(mov_rr) E2(mov_i) E2(movrt) E2(nott) E2(pref) E2(bclr_set_r) E2(bst_ld_r)
    E2(add) E2(addi) E2(addc) E2(addv) E2(sub) E2(subc) E2(subv) E2(neg) E2(negc)
    E2(cmp_eq) E2(cmp_hs) E2(cmp_ge) E2(cmp_hi) E2(cmp_gt) E2(cmp_str) E2(cmpeq_i) E2(cmppz)
    E2(cmppl) E2(dt) E2(exts_b) E2(exts_w) E2(extu_b) E2(extu_w) E2(mull) E2(mulr) E2(mulsw)
    E2(muluw) E2(dmuls) E2(dmulu) E2(clips_b) E2(clips_w) E2(clipu_b) E2(clipu_w) E2(div0s)
    E2(div0u) E2(div1) E2(divs) E2(divu) E2(and_) E2(or_) E2(xor_) E2(not_) E2(tst) E2(and_i) E2(or_i)
    E2(xor_i) E2(tst_i) E2(swapb) E2(swapw) E2(xtrct) E2(shll) E2(shlr) E2(shar) E2(rotl)
    E2(rotr) E2(rotcl) E2(rotcr) E2(shll2) E2(shlr2) E2(shll8) E2(shlr8) E2(shll16) E2(shlr16)
    E2(shad) E2(shld) E2(nop) E2(clrt) E2(sett) E2(clrmac) E2(movt)
    ESYS(sr) ESYS(gbr) ESYS(vbr) ESYS(mach) ESYS(macl) ESYS(pr) ESYS(fpul) ESYS(fpscr) ESYS(tbr)
    EMEM(1) EMEM(2) EMEM(4) E2(tstb_gbr) E2(andb_gbr) E2(orb_gbr) E2(xorb_gbr)
    E2(movml_push) E2(movml_pop) E2(movmu_push) E2(movmu_pop)
    E1(movw_pc) E1(movl_pc) E1(mova) E1(movi20) E1(movi20s) E1(op3001) E1(op3009)
    E1(bt) E1(bf) E1(bts) E1(bfs) E1(bra) E1(bsr) E1(braf) E1(bsrf) E1(jmp) E1(jsr) E1(rts)
    E1(jsrn) E1(jsrn_tbr) E1(rtsn) E1(rtvn)
    E2(fadd_) E2(fsub_) E2(fmul_) E2(fdiv_) E2(fmac_) E2(fsqrt_) E2(fcmp_eq) E2(fcmp_gt) E2(ftrc_) E2(float_)
    E2(fschg) E2(fmov_) E2(fneg_) E2(fabs_) E2(fsts_) E2(flds_) E2(fldi0_) E2(fldi1_)
    E2(fmov_ld_rm) E2(fmov_ld_rmp) E2(fmov_ld_r0rm) E2(fmov_st_rn) E2(fmov_st_mrn) E2(fmov_st_r0rn)
};
#define NFAST (sizeof FAST / sizeof FAST[0])
typedef char nfast_fits_a_byte[NFAST < 256 ? 1 : -1];
static void build_fast(void) {
    u32 op, i;
    for (i = 0; i < 256; i++) FN[i] = FS[i] = f_step;           /* 0: everything not in FAST */
    for (i = 0; i < NFAST; i++) { FN[i + 1] = FAST[i].fn; FS[i + 1] = FAST[i].slot; }
    for (op = 0; op < 65536; op++)
        for (i = 0; i < NFAST; i++) if (TAB[op] && TAB[op] == FAST[i].op) { IDX[op] = (u8)(i + 1); break; }
}
static void run_n(CPU *c, u64 n) {
    while (n > 1 && !c->stop) {
        /* the last instruction goes through step(), which leaves cur_pc right for a trace started later */
        if (c->mp || c->tr || c->rl || (_mm_getcsr() & 0xFFC0u) != 0x1F80u) { step(c); n--; continue; }
        c->iend = S->icount + (n - 1);
        f_step(c, 0, S->pc, n - 1);
        n = c->iend - S->icount + 1;
    }
    run_slow(c, n);
}
#else
static void build_fast(void) {}
static void run_n(CPU *c, u64 n) { run_slow(c, n); }
#endif

/* an interrupt (vec, level): accepted when not in a delay slot and level > the mask; the
   registers go to a bank when IBNR / IBCR allow it for this interrupt (vec 11 = NMI, 12 = UBC) */
static void bank_save(CPU *c, u32 vec) {
    u32 be_ = (S->ibnr >> 14) & 3, bn = S->ibnr & 0xF, *b; int i, use;
    u32 level = (S->sr >> 4) & 0xF;           /* already the accepted level */
    if (be_ == 3) use = (vec == 11 || vec == 12) ? 0 : (int)((S->ibcr >> level) & 1);
    else if (be_ == 1) use = !(vec == 11 || vec == 12);
    else use = 0;
    if (!use) return;
    if (bn < NBANK) {
        b = S->bank[bn];
        for (i = 0; i < 15; i++) b[i] = S->r[i];
        b[15] = S->mach; b[16] = vec * 4; b[17] = S->pr; b[18] = S->gbr; b[19] = S->macl;
        S->ibnr = (S->ibnr & ~0xFu) | (bn + 1); S->bank_saves++;
    } else {
        /* all banks used: overflow exception if BOVE, else onto the stack and SR.BO = 1 */
        S->bank_overflows++;
        if (S->ibnr & 0x2000u) { exception(c, 15, S->pc, -1); return; }
        S->r[15] -= 4; WR32(S->r[15], S->macl);
        S->r[15] -= 4; WR32(S->r[15], S->mach);
        S->r[15] -= 4; WR32(S->r[15], S->gbr);
        S->r[15] -= 4; WR32(S->r[15], S->pr);
        for (i = 14; i >= 0; i--) { S->r[15] -= 4; WR32(S->r[15], S->r[i]); }
        S->sr |= BOBIT;
    }
}

EXPORT u32 sh_sizeof(void) { return (u32)sizeof(State); }
EXPORT int sh_table_errors(void) { build_table(); return table_err; }
EXPORT CPU *sh_new(u8 *flash, u8 *ram, rd_fn r, wr_fn w) {
    CPU *c = (CPU *)calloc(1, sizeof(CPU));
    build_table();
    c->flash = flash; c->ram = ram; c->rd = r; c->wr = w;
    S->sr = 0xF0; S->fpscr = 0x00040001u;
    return c;
}
EXPORT void sh_hw_free(CPU *c);
EXPORT void sh_free(CPU *c) { sh_hw_free(c); free(c); }
EXPORT State *sh_state(CPU *c) { return &c->s; }
EXPORT void sh_reset(CPU *c) {
    S->pc = RD32(0); S->r[15] = RD32(4);
    S->vbr = 0; S->sr = 0xF0; S->in_slot = 0; S->ibnr = 0; S->fpscr = 0x00040001u;
}
EXPORT void sh_step(CPU *c) { step(c); }
EXPORT void sh_run(CPU *c, u64 n) { c->stop = 0; run_n(c, n); }
/* run until pc == stop (or n instructions); returns the instructions run */
EXPORT u64 sh_run_until(CPU *c, u64 n, u32 stop) { u64 k = 0; while (k < n && S->pc != stop) { step(c); k++; } return k; }
EXPORT int sh_interrupt(CPU *c, u32 vec, u32 level) {
    if (S->in_slot || (level <= ((S->sr >> 4) & 0xF) && vec != 11)) return 0;
    exception(c, vec, S->pc, (int)level);
    bank_save(c, vec);
    return 1;
}
EXPORT void sh_exception(CPU *c, u32 vec, u32 ret_pc, int imask) { exception(c, vec, ret_pc, imask); }
EXPORT u32 sh_trace(CPU *c, u32 *buf, u32 cap, u32 lo, u32 hi) {
    u32 n = c->tr_n;
    c->tr = buf; c->tr_cap = cap; c->tr_lo = lo; c->tr_hi = hi; c->tr_n = 0;
    return n;
}
EXPORT u32 sh_trace_count(CPU *c) { return c->tr_n; }
EXPORT u32 sh_reglog(CPU *c, u32 *buf, u32 cap, u32 nr, const u32 *rng) {
    u32 n = c->rl_n, k;
    if (nr > 64) nr = 64;
    for (k = 0; k < nr; k++) { c->rl_rng[k][0] = rng[2 * k]; c->rl_rng[k][1] = rng[2 * k + 1]; }
    c->rl = buf; c->rl_cap = cap; c->rl_nr = nr; c->rl_n = 0;
    return n;
}
EXPORT void sh_maps(CPU *c, struct Maps *m) { c->mp = m; }
EXPORT u32 sh_maps_sizeof(void) { return (u32)sizeof(struct Maps); }
/* the length (2 or 4) of the instruction at pc, for a disassembler */
EXPORT int sh_ilen(u32 op) { build_table(); return BR[op & 0xFFFF] == 2 ? 4 : 2; }

#include "sh7254hw.c"
