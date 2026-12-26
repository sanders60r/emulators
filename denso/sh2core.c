/* sh2core.c: C SH-2E core for the SH7058 (Denso engine ECUs), a line-for-line port of sh2.py.
 *
 * sh2.py is the reference: every rule here (FPU rounding and flags, MAC saturation, delay
 * slots, exceptions) is the one sh2.py follows from the SH-2E software manual, and
 * lockstep.py runs both cores side by side and compares them after every instruction.
 *
 * Memory: on-chip flash (1 MB at 0) is read directly and on-chip RAM (48 KB at 0xFFFF0000)
 * is read and written directly, both shared with the Python bus by pointer. Every other
 * access, flash writes included, calls back into the Python bus (sh7058.Bus._rd / _wr), so
 * the peripheral models and the access logs are the same ones the Python core uses.
 *
 * FPU: results are computed in double with the rounding mode set to toward-zero and then
 * truncated to single precision. Truncating a toward-zero double gives the toward-zero single
 * of the exact result, as the SH-2E FPU does (it always rounds toward zero). Products of two
 * singles are exact in double. The caller's rounding mode is restored after each operation.
 *
 * Build: denso\build_sh2core.bat (Visual Studio, /fp:strict).
 */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <fenv.h>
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
typedef u32 (*ev_fn)(u32 kind, u32 a, u32 b);
typedef struct HW HW;

/* Shared with Python (sh2fast.State): keep the two layouts the same. */
typedef struct {
    u32 r[16], f[16];
    u32 sr, gbr, vbr, mach, macl, pr, pc, fpul, fpscr;
    u32 in_slot, slot, slot_pc, halted, trap;
    u64 icount, slot_pcrel;
} State;

typedef struct {
    State s;
    u8 *flash, *ram;
    rd_fn rd; wr_fn wr;
    /* with the C peripherals on (sh_hw_enable): sh7058hw.c */
    int hw_on; HW *hw; u8 *cs1; ev_fn ev;
    /* access trace (sh_trace): 4 words per access in [tr_lo, tr_hi): pc, address,
       size | 0x100 for a write, value; tr_n counts on past tr_cap */
    u32 *tr; u32 tr_cap, tr_n, tr_lo, tr_hi;
    /* register log (sh_reglog): for each instruction with pc in one of the ranges, RL_WORDS
       words before it runs: pc, opcode, r0-r15, fpul, fr0-fr15, sr; and the access-trace
       count at that point (to line it up with sh_trace) */
    u32 *rl; u32 rl_cap, rl_n, rl_nr, rl_rng[64][2];
    /* coverage maps (sh_maps, for trace_export.py): see struct Maps */
    struct Maps *mp; u32 cur_pc;
} CPU;
/* Coverage maps, all arrays owned by the caller:
   xc[FLASH_END/2]       times each instruction halfword ran (flash)
   fc, fpc[FLASH_END]    data reads of each flash byte, and the last reading pc
                         (reads by a pc in skip[] are left out: whole-image checksum loops)
   wc, wf, wl[RAMN+CS1N] writes to each RAM byte, first and last writing pc: on-chip RAM
                         (index a - 0xFFFF0000), then the first 256 KB of CS1 RAM (index
                         RAMN + a - 0x400000)
   rc, rp[RAMN+CS1N]     reads of each RAM byte, last reading pc
   rk[3*cap], rv[3*cap]  every other access outside flash (on-chip registers, CS1 past 256 KB):
                         key pc, address, size | 0x100 write | 0x80000000 used;
                         value count, first value, last value (open hash, cap a power of 2)
   DMA transfers (sh7058hw.c) go through the same paths and show under the CPU's pc. */
#define RAMN 0xC000u
#define CS1N 0x40000u
struct Maps { u32 *xc, *fc, *fpc, *wc, *wf, *wl, *rc, *rp, *rk, *rv; u32 cap, n, lost, nskip, skip[16]; };
#define RL_WORDS 37

#define FLASH_END 0x100000u
#define RAM0 0xFFFF0000u
#define RAM1 0xFFFFC000u

/* ------------------------------------------------------------------ memory */
static int hw_rd(CPU *c, u32 a, int n, u32 *v);
static int hw_wr(CPU *c, u32 a, int n, u32 v);
static void hw_cs1(CPU *c, int w);
#define CS1_0 0x00400000u
#define CS1_1 0x00800000u
static inline u32 be(const u8 *p, int n) {
    if (n == 1) return p[0];
    if (n == 2) return ((u32)p[0] << 8) | p[1];
    return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3];
}
static void trace(CPU *c, u32 a, int n, u32 w, u32 v) {
    if (c->tr_n < c->tr_cap) {
        u32 *p = c->tr + 4 * c->tr_n;
        p[0] = c->s.pc - 2; p[1] = a; p[2] = (u32)n | w; p[3] = v;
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
    } else if (a >= CS1_0 && a + n <= CS1_0 + CS1N) {
        for (i = 0; i < (u32)n; i++) { m->rc[RAMN + a - CS1_0 + i]++; m->rp[RAMN + a - CS1_0 + i] = pc; }
    } else map_io(m, pc, a, (u32)n, v);
}
static void map_wr(CPU *c, u32 a, int n, u32 v) {
    struct Maps *m = c->mp; u32 pc = c->cur_pc, i;
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) {
        for (i = 0; i < (u32)n; i++) { u32 j = a - RAM0 + i; if (!m->wc[j]) m->wf[j] = pc; m->wc[j]++; m->wl[j] = pc; }
    } else if (a >= CS1_0 && a + n <= CS1_0 + CS1N) {
        for (i = 0; i < (u32)n; i++) { u32 j = RAMN + a - CS1_0 + i; if (!m->wc[j]) m->wf[j] = pc; m->wc[j]++; m->wl[j] = pc; }
    } else map_io(m, pc, a, (u32)n | 0x100u, v);
}
static inline u32 rd_(CPU *c, u32 a, int n);
static inline u32 rd(CPU *c, u32 a, int n) {
    if (c->mp) { u32 v = rd_(c, a, n); map_rd(c, a, n, v); if (c->tr && a >= c->tr_lo && a < c->tr_hi) trace(c, a, n, 0, v); return v; }
    if (c->tr && a >= c->tr_lo && a < c->tr_hi) { u32 v = rd_(c, a, n); trace(c, a, n, 0, v); return v; }
    return rd_(c, a, n);
}
static inline u32 rd_(CPU *c, u32 a, int n) {
    if (a < FLASH_END && a + n <= FLASH_END) return be(c->flash + a, n);
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) return be(c->ram + (a - RAM0), n);
    if (c->hw_on) {
        if (a >= 0xFFFFC000u) { u32 v; if (hw_rd(c, a, n, &v)) return v; }
        else if (a >= CS1_0 && a + n <= CS1_1) { hw_cs1(c, 0); return be(c->cs1 + (a - CS1_0), n); }
    }
    return c->rd(a, n);
}
static inline void wr(CPU *c, u32 a, int n, u32 v) {
    if (c->mp) map_wr(c, a, n, n == 1 ? (v & 0xFF) : n == 2 ? (v & 0xFFFF) : v);
    if (c->tr && a >= c->tr_lo && a < c->tr_hi) trace(c, a, n, 0x100, n == 1 ? (v & 0xFF) : n == 2 ? (v & 0xFFFF) : v);
    if (a >= RAM0 && a + n <= RAM1 && a + n > a) {
        u8 *p = c->ram + (a - RAM0);
        if (n == 1) p[0] = (u8)v;
        else if (n == 2) { p[0] = (u8)(v >> 8); p[1] = (u8)v; }
        else { p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v; }
        return;
    }
    v = n == 1 ? (v & 0xFF) : n == 2 ? (v & 0xFFFF) : v;
    if (c->hw_on) {
        if (a >= 0xFFFFC000u) { if (hw_wr(c, a, n, v)) return; }
        else if (a >= CS1_0 && a + n <= CS1_1) {
            u8 *p = c->cs1 + (a - CS1_0); int i;
            hw_cs1(c, 1);
            for (i = 0; i < n; i++) p[i] = (u8)(v >> (8 * (n - 1 - i)));
            return;
        }
    }
    c->wr(a, n, v);
}
#define RD8(a) rd(c, (a), 1)
#define RD16(a) rd(c, (a), 2)
#define RD32(a) rd(c, (a), 4)
#define WR8(a, v) wr(c, (a), 1, (v))
#define WR16(a, v) wr(c, (a), 2, (v))
#define WR32(a, v) wr(c, (a), 4, (v))

/* ------------------------------------------------------------------ cpu */
#define S (&c->s)
#define T_ (S->sr & 1)
#define SET_T(x) (S->sr = (S->sr & ~1u) | ((x) ? 1u : 0u))
#define N_ ((op >> 8) & 0xF)
#define M_ ((op >> 4) & 0xF)
#define SBIT 2u
#define QBIT 0x100u
#define MBIT 0x200u

static void exception(CPU *c, u32 vec, u32 ret_pc, int imask) {
    S->r[15] -= 4; WR32(S->r[15], S->sr);
    S->r[15] -= 4; WR32(S->r[15], ret_pc);
    if (imask >= 0) S->sr = (S->sr & ~0xF0u) | ((u32)imask << 4);
    S->pc = RD32(S->vbr + 4 * vec); S->in_slot = 0; S->halted = 0;
}
static inline void delayed(CPU *c, u32 pc, u32 target) { S->slot = target; S->in_slot = 1; S->slot_pc = pc; }
static inline u32 pcrel_base(CPU *c, u32 pc) {
    if (S->in_slot) { S->slot_pcrel++; return S->slot + 2; }
    return pc + 4;
}

typedef void (*op_fn)(CPU *c, u32 op, u32 pc);
#define OP(name) static void name(CPU *c, u32 op, u32 pc)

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
OP(ld##sz##_gbr) { S->r[0] = ext(rd(c, S->gbr + (op & 0xFF) * sz, sz), sz); }
#define STORES(sz) \
OP(st##sz##_rn) { wr(c, S->r[N_], sz, S->r[M_]); } \
OP(st##sz##_mrn) { u32 n = N_, m = M_; u32 v = S->r[m]; u32 a = S->r[n] - sz; wr(c, a, sz, v); S->r[n] = a; } \
OP(st##sz##_r0rn) { wr(c, S->r[0] + S->r[N_], sz, S->r[M_]); } \
OP(st##sz##_drn) { wr(c, S->r[N_] + (op & 0xF) * sz, sz, S->r[M_]); } \
OP(st##sz##_r0_drn) { wr(c, S->r[M_] + (op & 0xF) * sz, sz, S->r[0]); } \
OP(st##sz##_gbr) { wr(c, S->gbr + (op & 0xFF) * sz, sz, S->r[0]); }
LOADS(1) LOADS(2) LOADS(4) STORES(1) STORES(2) STORES(4)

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
OP(mulsw) { S->macl = (u32)((s32)(s16)S->r[N_] * (s32)(s16)S->r[M_]); }
OP(muluw) { S->macl = (S->r[N_] & 0xFFFF) * (S->r[M_] & 0xFFFF); }
OP(dmuls) { u64 p = (u64)((s64)(s32)S->r[N_] * (s64)(s32)S->r[M_]); S->mach = (u32)(p >> 32); S->macl = (u32)p; }
OP(dmulu) { u64 p = (u64)S->r[N_] * S->r[M_]; S->mach = (u32)(p >> 32); S->macl = (u32)p; }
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
    (void)old_q;   /* sh2.py's two old_q branches are the same */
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
OP(rte) {
    u32 target = RD32(S->r[15]); S->r[15] += 4;
    S->sr = RD32(S->r[15]) & 0x3F3; S->r[15] += 4;
    delayed(c, pc, target);
}
OP(trapa) { exception(c, op & 0xFF, pc + 2, -1); }

/* system */
OP(nop) { (void)c; (void)op; (void)pc; }
OP(clrt) { SET_T(0); }
OP(sett) { SET_T(1); }
OP(clrmac) { S->mach = S->macl = 0; }
OP(movt) { S->r[N_] = T_; }
OP(sleep_) { S->halted = 1; }

#define CV (1u << 16)
#define CZ (1u << 15)
#define EV (1u << 11)
#define EZ (1u << 10)
#define FV (1u << 6)
#define FZ (1u << 5)
#define FPSCR_RW (CV | CZ | EV | EZ | FV | FZ)
#define FPSCR_FIXED 0x00040001u

enum { R_SR, R_GBR, R_VBR, R_MACH, R_MACL, R_PR, R_FPUL, R_FPSCR };
static inline u32 *regp(CPU *c, int id) {
    switch (id) {
    case R_SR: return &S->sr; case R_GBR: return &S->gbr; case R_VBR: return &S->vbr;
    case R_MACH: return &S->mach; case R_MACL: return &S->macl; case R_PR: return &S->pr;
    case R_FPUL: return &S->fpul; default: return &S->fpscr;
    }
}
static inline void wrreg(CPU *c, int id, u32 v) {
    if (id == R_SR) v &= 0x3F3;
    else if (id == R_FPSCR) v = (v & FPSCR_RW) | FPSCR_FIXED;
    *regp(c, id) = v;
}
#define SYSREG(nm, id) \
OP(sts_##nm) { S->r[N_] = *regp(c, id); } \
OP(stsl_##nm) { u32 n = N_; u32 a = S->r[n] - 4; WR32(a, *regp(c, id)); S->r[n] = a; } \
OP(lds_##nm) { wrreg(c, id, S->r[N_]); } \
OP(ldsl_##nm) { u32 n = N_; u32 v = RD32(S->r[n]); S->r[n] += 4; wrreg(c, id, v); }
SYSREG(sr, R_SR) SYSREG(gbr, R_GBR) SYSREG(vbr, R_VBR) SYSREG(mach, R_MACH) SYSREG(macl, R_MACL)
SYSREG(pr, R_PR) SYSREG(fpul, R_FPUL) SYSREG(fpscr, R_FPSCR)

/* ------------------------------------------------------------------ FPU (SH-2E) */
enum { TZ, TN, TI, TQ, TS };
#define QNAN 0x7FBFFFFFu
static inline int ftype(u32 x) {
    u32 a = x & 0x7FFFFFFFu;
    if (a < 0x00800000u) return TZ;
    if (a < 0x7F800000u) return TN;
    if (a == 0x7F800000u) return TI;
    return (a & 0x00400000u) ? TS : TQ;
}
static inline u32 fsign(u32 x) { return x >> 31; }
static inline u32 finf(u32 sg) { return sg ? 0xFF800000u : 0x7F800000u; }
static inline u32 fzero(u32 sg) { return sg ? 0x80000000u : 0u; }
static inline double fval(u32 x) {
    float f; if (ftype(x) != TN) return 0.0;
    memcpy(&f, &x, 4); return (double)f;
}
/* a value already rounded toward zero in double -> single, toward zero: +0 for 0,
   signed zero below the normal range, largest finite above it */
static u32 d2f_rz(double d) {
    u64 b; u32 sg; int be_;
    if (d == 0.0) return 0;
    memcpy(&b, &d, 8); sg = (u32)(b >> 63);
    be_ = (int)((b >> 52) & 0x7FF) - 1023 + 127;
    if (be_ <= 0) return sg << 31;
    if (be_ >= 0xFF) return sg ? 0xFF7FFFFFu : 0x7F7FFFFFu;
    return (sg << 31) | ((u32)be_ << 23) | (u32)((b >> 29) & 0x7FFFFF);
}
static void f_invalid(CPU *c) { S->fpscr |= CV | FV; if (S->fpscr & EV) S->trap = 1; }
static void f_dz(CPU *c) { S->fpscr |= CZ | FZ; if (S->fpscr & EZ) S->trap = 1; }

/* Each returns the result; S->trap set means an enabled FPU exception: stop, commit nothing. */
static u32 fadd(CPU *c, u32 x, u32 y) {
    int tx = ftype(x), ty = ftype(y); volatile double v; int old;
    if (tx == TS || ty == TS) { f_invalid(c); return QNAN; }
    if (tx == TQ || ty == TQ) return QNAN;
    if (tx == TI) {
        if (ty == TI && fsign(x) != fsign(y)) { f_invalid(c); return QNAN; }
        return finf(fsign(x));
    }
    if (ty == TI) return finf(fsign(y));
    if (tx == TZ && ty == TZ) return fzero(fsign(x) & fsign(y));
    old = fegetround(); fesetround(FE_TOWARDZERO);
    v = fval(x) + fval(y);
    fesetround(old);
    return d2f_rz(v);
}
static u32 fmul(CPU *c, u32 x, u32 y) {
    int tx = ftype(x), ty = ftype(y); u32 sg = fsign(x) ^ fsign(y); u32 r;
    if (tx == TS || ty == TS) { f_invalid(c); return QNAN; }
    if (tx == TQ || ty == TQ) return QNAN;
    if ((tx == TZ && ty == TI) || (tx == TI && ty == TZ)) { f_invalid(c); return QNAN; }
    if (tx == TI || ty == TI) return finf(sg);
    if (tx == TZ || ty == TZ) return fzero(sg);
    r = d2f_rz(fval(x) * fval(y));          /* exact in double */
    return r;
}
static u32 fdiv(CPU *c, u32 m, u32 n) {    /* FRn / FRm */
    int tm = ftype(m), tn = ftype(n); u32 sg = fsign(m) ^ fsign(n); volatile double v; int old;
    if (tm == TS || tn == TS) { f_invalid(c); return QNAN; }
    if (tm == TQ || tn == TQ) return QNAN;
    if (tm == TZ) {
        if (tn == TZ) { f_invalid(c); return QNAN; }
        if (tn == TI) return finf(sg);
        f_dz(c); return finf(sg);
    }
    if (tm == TI) {
        if (tn == TI) { f_invalid(c); return QNAN; }
        return fzero(sg);
    }
    if (tn == TI) return finf(sg);
    if (tn == TZ) return fzero(sg);
    old = fegetround(); fesetround(FE_TOWARDZERO);
    v = fval(n) / fval(m);
    fesetround(old);
    return d2f_rz(v);
}
#define FPU_BEGIN S->fpscr &= ~(CV | CZ); S->trap = 0;
#define FPU_TRAP() do { S->trap = 0; exception(c, 13, pc + 2, -1); return; } while (0)

OP(fadd_) { u32 n = N_, m = M_, r; FPU_BEGIN r = fadd(c, S->f[m], S->f[n]); if (S->trap) FPU_TRAP(); S->f[n] = r; }
OP(fsub_) {
    u32 n = N_, m = M_, x = S->f[m], r; int t = ftype(x);
    FPU_BEGIN
    if (t != TQ && t != TS) x ^= 0x80000000u;
    r = fadd(c, x, S->f[n]); if (S->trap) FPU_TRAP(); S->f[n] = r;
}
OP(fmul_) { u32 n = N_, m = M_, r; FPU_BEGIN r = fmul(c, S->f[m], S->f[n]); if (S->trap) FPU_TRAP(); S->f[n] = r; }
OP(fdiv_) { u32 n = N_, m = M_, r; FPU_BEGIN r = fdiv(c, S->f[m], S->f[n]); if (S->trap) FPU_TRAP(); S->f[n] = r; }
OP(fmac_) {
    u32 n = N_, m = M_, t, keep, r;
    FPU_BEGIN
    t = fmul(c, S->f[0], S->f[m]); if (S->trap) FPU_TRAP();
    keep = S->fpscr; S->fpscr &= ~(CV | CZ);
    r = fadd(c, t, S->f[n]); if (S->trap) FPU_TRAP();
    S->f[n] = r; S->fpscr |= keep;
}
enum { C_INV, C_UO, C_EQ, C_GT, C_NOTGT };
static int fcmp_chk(u32 m, u32 n) {
    int tm = ftype(m), tn = ftype(n); double a, b;
    if (tm == TS || tn == TS) return C_INV;
    if (tm == TQ || tn == TQ) return C_UO;
    if (tm == TI || tn == TI) {
        if (tm == TI && tn == TI && fsign(m) == fsign(n)) return C_EQ;
        if (tn == TI) return fsign(n) ? C_NOTGT : C_GT;
        return fsign(m) ? C_GT : C_NOTGT;
    }
    a = fval(n); b = fval(m);
    return a == b ? C_EQ : a > b ? C_GT : C_NOTGT;
}
static void fcmp(CPU *c, u32 op, u32 pc, int gt) {
    int r;
    FPU_BEGIN
    r = fcmp_chk(S->f[M_], S->f[N_]);
    if (r == C_INV || (gt && r == C_UO)) {
        f_invalid(c); if (S->trap) FPU_TRAP();
        SET_T(0); return;
    }
    SET_T(r == (gt ? C_GT : C_EQ));
}
OP(fcmp_eq) { fcmp(c, op, pc, 0); }
OP(fcmp_gt) { fcmp(c, op, pc, 1); }
OP(fneg_) {
    u32 n = N_, x = S->f[n]; int t = ftype(x);
    FPU_BEGIN
    if (t == TS) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN; }
    else if (t == TQ) S->f[n] = QNAN;
    else if (t == TZ) S->f[n] = fzero(1 - fsign(x));
    else S->f[n] = x ^ 0x80000000u;
}
OP(fabs_) {
    u32 n = N_, x = S->f[n]; int t = ftype(x);
    FPU_BEGIN
    if (t == TS) { f_invalid(c); if (S->trap) FPU_TRAP(); S->f[n] = QNAN; }
    else if (t == TQ) S->f[n] = QNAN;
    else if (t == TZ) S->f[n] = 0;
    else S->f[n] = x & 0x7FFFFFFFu;
}
OP(ftrc_) {
    u32 x = S->f[N_]; int bad = -1;
    FPU_BEGIN
    if (fsign(x) == 0) {
        if ((x & 0x7FFFFFFFu) > 0x7F800000u) bad = 1;
        else if (x > 0x4EFFFFFFu) bad = 0;
    } else if (x > 0xCF000000u) bad = 1;
    if (bad >= 0) {
        f_invalid(c); if (S->trap) FPU_TRAP();
        S->fpul = bad ? 0x80000000u : 0x7FFFFFFFu; return;
    }
    S->fpul = (u32)(s32)fval(x);             /* toward zero */
}
OP(float_) { FPU_BEGIN S->f[N_] = d2f_rz((double)(s32)S->fpul); }
OP(fmov_) { S->f[N_] = S->f[M_]; }
OP(fmov_ld_rm) { S->f[N_] = RD32(S->r[M_]); }
OP(fmov_ld_rmp) { u32 n = N_, m = M_; S->f[n] = RD32(S->r[m]); S->r[m] += 4; }
OP(fmov_ld_r0rm) { S->f[N_] = RD32(S->r[0] + S->r[M_]); }
OP(fmov_st_rn) { WR32(S->r[N_], S->f[M_]); }
OP(fmov_st_mrn) { u32 n = N_, m = M_; u32 a = S->r[n] - 4; WR32(a, S->f[m]); S->r[n] = a; }
OP(fmov_st_r0rn) { WR32(S->r[0] + S->r[N_], S->f[M_]); }
OP(fsts_) { S->f[N_] = S->fpul; }
OP(flds_) { S->fpul = S->f[N_]; }
OP(fldi0_) { S->f[N_] = 0; }
OP(fldi1_) { S->f[N_] = 0x3F800000u; }

/* ------------------------------------------------------------------ decode table (as sh2.py) */
typedef struct { const char *pat; op_fn fn; int br; } Pat;
static const Pat PATTERNS[] = {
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

static void build_table(void) {
    static int built = 0; size_t i;
    if (built) return;
    for (i = 0; i < sizeof PATTERNS / sizeof PATTERNS[0]; i++) {
        const char *p = PATTERNS[i].pat; u32 fixed = 0, mask = 0, k; int free_[16], nf = 0, j;
        for (j = 0; j < 16; j++) {
            if (p[j] == '0' || p[j] == '1') { mask |= 1u << (15 - j); if (p[j] == '1') fixed |= 1u << (15 - j); }
            else free_[nf++] = 15 - j;
        }
        for (k = 0; k < (1u << nf); k++) {
            u32 op = fixed;
            for (j = 0; j < nf; j++) if ((k >> j) & 1) op |= 1u << free_[j];
            if (TAB[op]) table_err++;
            TAB[op] = PATTERNS[i].fn; BR[op] = (u8)PATTERNS[i].br;
        }
    }
    built = 1;
}

/* ------------------------------------------------------------------ run */
static void step(CPU *c) {
    u32 pc, op, target; int in_slot; op_fn fn;
    if (S->halted) { S->icount++; return; }
    pc = S->pc;
    op = pc < FLASH_END - 1 ? ((u32)c->flash[pc] << 8) | c->flash[pc + 1] : RD16(pc);   /* code is in flash */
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
    if (in_slot && BR[op]) {                  /* branch in a delay slot: slot illegal */
        S->in_slot = 0; exception(c, 6, S->slot_pc, -1); S->icount++; return;
    }
    S->pc = pc + 2;
    if (!fn) {
        S->in_slot = 0;
        exception(c, in_slot ? 6 : 4, in_slot ? S->slot_pc : pc, -1); S->icount++; return;
    }
    fn(c, op, pc);
    S->icount++;
    if (in_slot) { S->in_slot = 0; S->pc = target; }
}

EXPORT u32 sh_sizeof(void) { return (u32)sizeof(State); }
EXPORT int sh_table_errors(void) { build_table(); return table_err; }

EXPORT CPU *sh_new(u8 *flash, u8 *ram, rd_fn r, wr_fn w) {
    CPU *c = (CPU *)calloc(1, sizeof(CPU));
    build_table();
    c->flash = flash; c->ram = ram; c->rd = r; c->wr = w;
    S->sr = 0xF0; S->fpscr = FPSCR_FIXED;
    return c;
}
EXPORT void sh_free(CPU *c) { free(c->hw); free(c); }
EXPORT State *sh_state(CPU *c) { return &c->s; }
EXPORT void sh_reset(CPU *c) {
    S->pc = RD32(0); S->r[15] = RD32(4);
    S->vbr = 0; S->sr = 0xF0; S->in_slot = 0;
}
EXPORT void sh_step(CPU *c) { step(c); }
EXPORT void sh_run(CPU *c, u64 n) { while (n--) step(c); }
EXPORT u64 sh_run_until(CPU *c, u64 n, u32 stop) { u64 k = 0; while (k < n && c->s.pc != stop) { step(c); k++; } return k; }
EXPORT int sh_interrupt(CPU *c, u32 vec, u32 level) {
    if (S->in_slot || level <= ((S->sr >> 4) & 0xF)) return 0;
    exception(c, vec, S->pc, (int)level); return 1;
}
EXPORT void sh_exception(CPU *c, u32 vec, u32 ret_pc, int imask) { exception(c, vec, ret_pc, imask); }
/* trace accesses to [lo, hi) into buf (cap records of 4 words); buf 0 stops; returns the
   count so far (it goes on past cap) */
EXPORT u32 sh_trace(CPU *c, u32 *buf, u32 cap, u32 lo, u32 hi) {
    u32 n = c->tr_n;
    c->tr = buf; c->tr_cap = cap; c->tr_lo = lo; c->tr_hi = hi; c->tr_n = 0;
    return n;
}
EXPORT u32 sh_trace_count(CPU *c) { return c->tr_n; }
/* log registers before each instruction whose pc is in one of nr ranges (lo, hi pairs in
   rng); buf 0 stops; returns the count so far (it goes on past cap) */
EXPORT u32 sh_reglog(CPU *c, u32 *buf, u32 cap, u32 nr, const u32 *rng) {
    u32 n = c->rl_n, k;
    if (nr > 64) nr = 64;
    for (k = 0; k < nr; k++) { c->rl_rng[k][0] = rng[2 * k]; c->rl_rng[k][1] = rng[2 * k + 1]; }
    c->rl = buf; c->rl_cap = cap; c->rl_nr = nr; c->rl_n = 0;
    return n;
}
/* coverage maps on (m) or off (0) */
EXPORT void sh_maps(CPU *c, struct Maps *m) { c->mp = m; }
EXPORT u32 sh_maps_sizeof(void) { return (u32)sizeof(struct Maps); }
EXPORT void sh_free_hw(CPU *c) { free(c->hw); c->hw = 0; c->hw_on = 0; }

#include "sh7058hw.c"
static void hw_cs1(CPU *c, int w) { if (w) c->hw->cs1_w++; else c->hw->cs1_r++; }
