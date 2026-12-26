/*
 * ppccore.c - fast PowerPC (MPC561/MPC563 RCPU) core for the ME9 emulator.
 *
 * The C counterpart of me9/ppc.py, kept instruction-for-instruction equal to it
 * (me9/lockstep.py runs both side by side). Same conventions as the Python core:
 *   - instructions run in chunks of 32; the instruction count, and so TB / DEC / PIT, advance
 *     at the end of each chunk; the decrementer and the external interrupt are taken there;
 *   - memory regions (flash, DECRAM, DPTRAM, CALRAM, CS1-CS3) are plain arrays owned by Python
 *     (bus.Bus) and handed over by pointer; every other address calls back into Python
 *     (periph.Regs and the device models in me9hw.py);
 *   - the USIU interrupt controller, the PIT and the time-base reference registers are
 *     native here (they are polled every chunk), with the same behaviour as me9hw.Intc / Pit /
 *     TbRef.
 *
 * Build: me9\build_ppccore.bat (Visual Studio, /O2 /fp:precise).
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

typedef uint8_t u8; typedef uint32_t u32; typedef uint64_t u64; typedef int32_t s32; typedef int64_t s64;
typedef u32 (*rd_fn)(u32 a, int n);
typedef void (*wr_fn)(u32 a, int n, u32 v);

#define M32 0xFFFFFFFFu
#define EE 0x8000u
#define FPB 0x2000u
#define ME 0x1000u
#define IP 0x40u
#define RI 0x2u
#define SO 0x80000000u
#define OV 0x40000000u
#define CA 0x20000000u
#define V_EXT 0x500u
#define V_FPUNAVAIL 0x800u
#define V_DEC 0x900u
#define V_SC 0xC00u
#define B 0x400000u
#define NTRACE 64
#define MAXTP 1024

enum { OK = 0, E_UNIMPL = 1, E_STOP = 2, E_CB = 3, E_EVENT = 4 };

typedef struct {
    /* architectural state (layout read by ppcfast.py) */
    u32 r[32];
    u64 f[32];
    u32 cr, xer, lr, ctr, msr, fpscr, srr0, srr1, sprg[4], pc;
    u64 icount;
    s64 tb_base;
    u32 tb_div, dec_val;
    u64 dec_at;
    s32 dec_seen;
    u32 partnum, masknum, immr_lo;
    u32 err, err_ins, err_pc;
    u32 exc_count, last_exc_vec, last_exc_srr0;
    /* native USIU registers */
    u32 siumcr, levels, imb, simask, simask2, simask3, taken;
    u32 piscr, pitc, pit_asserted, pit_tick;
    s64 pit_due;                    /* -1 = not counting */
    u32 tbscr, ref0, ref1, tb_last, tb_asserted, tb_ticks;
    u32 cb_error;                   /* set by Python when a callback raised */
    u32 stop_req;
    u64 event_at;                   /* chunk end at which cpu_run returns E_EVENT (Python models) */
    /* private */
    u32 spr[1024];
    u8 *flash, *decram, *dptram, *calram, *cs1, *cs2, *cs3;
    rd_fn rd; wr_fn wr;
    u32 trace[NTRACE]; u32 tpos;
    u8 *tp_map;                     /* 1 bit per word of 0..0x1FFFFF: trace point */
    u8 *stop_map;                   /* 1 bit per word of 0..0x1FFFFF: stop point */
    u32 *tp_buf; u32 tp_cap, tp_len; /* records: pc, icount lo, r3, lr */
    /* optional RAM write map over CALRAM (0..0x7FFF) and CS1 (0x8000..0x47FFF) */
    u32 *w_cnt, *w_first, *w_last;
    u32 *r_cnt, *r_last;            /* optional RAM read map, same indexing */
    u32 *f_cnt, *f_pc, *f_lr;       /* optional flash data-read map, index = image offset
                                       (0..0x1FFFFF, and 0x400000..0x5FFFFF aliased): count,
                                       last reading PC, LR at that read */
    u8 *f_skip;                     /* 1 bit per word of 0..0x1FFFFF: reads by this PC not mapped */
    u32 *x_cnt;                     /* optional execution map: times each word of 0..0x1FFFFF ran */
} CPU;
#define WMAP_N (0x8000 + 0x40000)
static inline void rmark(CPU *c, u32 a, int n) {
    u32 i;
    if (a >= 0x800000u && a < 0x840000u) i = 0x8000 + (a - 0x800000u);
    else if (a >= 0x7F8000u && a < 0x800000u) i = a - 0x7F8000u;
    else return;
    for (; n > 0 && i < WMAP_N; n--, i++) {
        if (c->r_cnt[i] != 0xFFFFFFFFu) c->r_cnt[i]++;
        c->r_last[i] = c->pc;
    }
}
static inline void fmark(CPU *c, u32 a, int n) {
    u32 i;
    if (a < 0x200000u) i = a;
    else if (a >= 0x400000u && a < 0x600000u) i = a - 0x400000u;
    else return;
    { u32 w = (c->pc & 0x1FFFFF) >> 2; if (c->f_skip[w >> 3] & (1 << (w & 7))) return; }
    for (; n > 0 && i < 0x200000u; n--, i++) {
        if (c->f_cnt[i] != 0xFFFFFFFFu) c->f_cnt[i]++;
        c->f_pc[i] = c->pc; c->f_lr[i] = c->lr;
    }
}
static inline void wmark(CPU *c, u32 a, int n) {
    u32 i;
    if (a >= 0x800000u && a < 0x840000u) i = 0x8000 + (a - 0x800000u);
    else if (a >= 0x7F8000u && a < 0x800000u) i = a - 0x7F8000u;
    else return;
    for (; n > 0 && i < WMAP_N; n--, i++) {
        if (!c->w_cnt[i]) c->w_first[i] = c->pc;
        if (c->w_cnt[i] != 0xFFFFFFFFu) c->w_cnt[i]++;
        c->w_last[i] = c->pc;
    }
}

/* ------------------------------------------------------------------ memory */
static inline u8 *rptr(CPU *c, u32 a) {
    if (a < 0x200000u) return c->flash + a;
    if (a >= 0x400000u && a < 0x600000u) return c->flash + (a - 0x400000u);
    if (a >= 0x800000u && a < 0x840000u) return c->cs1 + (a - 0x800000u);
    if (a >= 0x7F8000u && a < 0x800000u) return c->calram + (a - 0x7F8000u);
    if (a >= 0x702000u && a < 0x704000u) return c->dptram + (a - 0x702000u);
    if (a >= 0x6F8000u && a < 0x6F8800u) return c->decram + (a - 0x6F8000u);
    if (a >= 0x900000u && a < 0x940000u) return c->cs2 + (a - 0x900000u);
    if (a >= 0xA00000u && a < 0xA08000u) return c->cs3 + (a - 0xA00000u);
    return 0;
}
static inline u8 *wptr(CPU *c, u32 a) {
    if (a >= 0x800000u && a < 0x840000u) return c->cs1 + (a - 0x800000u);
    if (a >= 0x7F8000u && a < 0x800000u) return c->calram + (a - 0x7F8000u);
    if (a >= 0x702000u && a < 0x704000u) return c->dptram + (a - 0x702000u);
    if (a >= 0x6F8000u && a < 0x6F8800u) return c->decram + (a - 0x6F8000u);
    if (a >= 0x900000u && a < 0x940000u) return c->cs2 + (a - 0x900000u);
    if (a >= 0xA00000u && a < 0xA08000u) return c->cs3 + (a - 0xA00000u);
    return 0;
}

/* ---- native USIU registers (same behaviour as me9hw.Intc / Pit / TbRef) ---- */
static void pit_update(CPU *c) {
    u32 lvl = c->piscr >> 8, bits = 0, n;
    if ((c->piscr & 0x80) && (c->piscr & 4))
        for (n = 0; n < 8; n++) if (lvl & (0x80u >> n)) bits |= 1u << n;
    c->levels = (c->levels & ~c->pit_asserted) | bits; c->pit_asserted = bits;
}
static void tb_update(CPU *c) {
    u32 t = c->tbscr, bits = 0, n;
    if (((t & 0x80) && (t & 8)) || ((t & 0x40) && (t & 4))) {
        u32 lvl = t >> 8;
        for (n = 0; n < 8; n++) if (lvl & (0x80u >> n)) bits |= 1u << n;
    }
    c->levels = (c->levels & ~c->tb_asserted) | bits; c->tb_asserted = bits;
}
static inline u64 tbv(CPU *c) { return (u64)(c->tb_base + (s64)(c->icount / c->tb_div)); }
static inline u32 decv(CPU *c) { return (u32)(c->dec_val - (u32)((c->icount - c->dec_at) / c->tb_div)); }

static void poll_sources(CPU *c) {
    /* Pit.poll then TbRef.poll (order of me9hw Intc.sources) */
    if (c->pit_due >= 0 && (s64)c->icount >= c->pit_due) {
        c->piscr |= 0x80;
        c->pit_due = (s64)c->icount + (s64)(c->pitc + 1) * c->pit_tick;
        pit_update(c);
    }
    {
        u32 now = (u32)tbv(c), last = c->tb_last, span;
        if (now != last) {
            u32 d;
            span = now - last;
            d = c->ref0 - last; if (d > 0 && d <= span) { c->tbscr |= 0x80; c->tb_ticks++; }
            d = c->ref1 - last; if (d > 0 && d <= span) { c->tbscr |= 0x40; c->tb_ticks++; }
            c->tb_last = now;
            tb_update(c);
        }
    }
}
static const int LVL_REG[8] = {1, 3, 5, 7, 9, 11, 13, 15};
static const int LVL_EIC[8] = {1, 7, 13, 19, 25, 31, 37, 43};
static const int IMBBITS[32] = {2, 3, 4, 5, 8, 9, 10, 11, 14, 15, 16, 17, 20, 21, 22, 23, 26, 27, 28, 29,
                                32, 33, 34, 35, 38, 39, 40, 41, 44, 45, 46, 47};
static inline int eic(CPU *c) { return (c->siumcr & 0x20) != 0; }
static u32 pend_reg(CPU *c) {
    u32 v = 0; int n;
    for (n = 0; n < 8; n++) if ((c->levels >> n) & 1) v |= 0x80000000u >> LVL_REG[n];
    return v;
}
static u64 pend_eic(CPU *c) {
    u64 v = 0; int n;
    poll_sources(c);
    for (n = 0; n < 8; n++) if ((c->levels >> n) & 1) v |= (u64)1 << (47 - LVL_EIC[n]);
    for (n = 0; n < 32; n++) if ((c->imb >> n) & 1) v |= (u64)1 << (47 - IMBBITS[n]);
    return v;
}
static int bitlen64(u64 x) { int n = 0; while (x) { n++; x >>= 1; } return n; }
static int active(CPU *c) {  /* -1 = none */
    if (eic(c)) {
        u64 p = pend_eic(c) & (((u64)c->simask2 << 16) | (c->simask3 >> 16));
        if (!p) return -1;
        return 47 - (bitlen64(p) - 1);
    } else {
        u32 p;
        poll_sources(c);
        p = pend_reg(c) & c->simask;
        if (!p) return -1;
        return 31 - (bitlen64(p) - 1);
    }
}
static int pending(CPU *c) {
    poll_sources(c);
    if (!(c->levels || c->imb)) return 0;
    return active(c) >= 0;
}
static u32 sivec(CPU *c) {
    int n = active(c);
    if (n < 0) return eic(c) ? 0 : 0x3C000000u;
    c->taken++;
    return ((u32)n * 4) << 24;
}
/* 32-bit register images and writes (like me9hw.Reg: put(v << sh, mask)) */
static int nreg(u32 base) {
    switch (base) {
    case 0x6FC010: case 0x6FC014: case 0x6FC01C: case 0x6FC040: case 0x6FC044: case 0x6FC048:
    case 0x6FC04C: case 0x6FC200: case 0x6FC204: case 0x6FC208: case 0x6FC240: case 0x6FC244:
        return 1;
    }
    return 0;
}
static u32 nreg_get(CPU *c, u32 base) {
    switch (base) {
    case 0x6FC010: return pend_reg(c);
    case 0x6FC014: return c->simask;
    case 0x6FC01C: return sivec(c);
    case 0x6FC040: return (u32)((pend_eic(c) >> 16) & M32);
    case 0x6FC044: return (u32)((pend_eic(c) & 0xFFFF) << 16);
    case 0x6FC048: return c->simask2;
    case 0x6FC04C: return c->simask3;
    case 0x6FC200: return c->tbscr << 16;
    case 0x6FC204: return c->ref0;
    case 0x6FC208: return c->ref1;
    case 0x6FC240: return c->piscr << 16;
    case 0x6FC244: return c->pitc << 16;
    }
    return 0;
}
static void nreg_put(CPU *c, u32 base, u32 v, u32 m) {
    switch (base) {
    case 0x6FC014: c->simask = (c->simask & ~m) | v; break;
    case 0x6FC048: c->simask2 = (c->simask2 & ~m) | v; break;
    case 0x6FC04C: c->simask3 = (c->simask3 & ~m) | v; break;
    case 0x6FC200: {
        u32 st;
        if (!(m & 0xFFFF0000u)) break;
        v >>= 16;
        st = c->tbscr & 0xC0 & ~(v & 0xC0);
        c->tbscr = (v & 0xFF3F) | st;
        tb_update(c); break;
    }
    case 0x6FC204: c->ref0 = (c->ref0 & ~m) | v; break;
    case 0x6FC208: c->ref1 = (c->ref1 & ~m) | v; break;
    case 0x6FC240: {
        u32 ps, was_on;
        if (!(m & 0xFFFF0000u)) break;
        v >>= 16;
        ps = c->piscr & 0x80;
        if (v & 0x80) ps = 0;
        was_on = c->piscr & 1;
        c->piscr = (v & 0xFF07) | ps;
        if (!(v & 1)) c->pit_due = -1;
        else if (!was_on) c->pit_due = (s64)c->icount + (s64)(c->pitc + 1) * c->pit_tick;
        pit_update(c); break;
    }
    case 0x6FC244: c->pitc = ((((c->pitc << 16) & ~m) | v) >> 16) & 0xFFFF; break;
    default: break;  /* SIPEND, SIVEC, SIPEND2/3: read-only */
    }
}

static u32 slow_rd(CPU *c, u32 a, int n) {
    u32 base = a & ~3u;
    if (base == 0x6FC000u) {
        int sh = 8 * (4 - n - (int)(a - base));
        return (c->siumcr >> sh) & (n == 4 ? M32 : ((1u << (8 * n)) - 1));
    }
    if (nreg(base)) {
        int sh = 8 * (4 - n - (int)(a - base));
        return (nreg_get(c, base) >> sh) & (n == 4 ? M32 : ((1u << (8 * n)) - 1));
    }
    return c->rd(a, n);
}
static void slow_wr(CPU *c, u32 a, int n, u32 v) {
    u32 base = a & ~3u;
    if (base == 0x6FC000u || nreg(base)) {
        int sh = 8 * (4 - n - (int)(a - base));
        u32 m = (n == 4 ? M32 : ((1u << (8 * n)) - 1)) << sh;
        v = (v << sh) & m;
        if (base == 0x6FC000u) c->siumcr = (c->siumcr & ~m) | v;
        else nreg_put(c, base, v, m);
        return;
    }
    c->wr(a, n, v);
}

static inline u32 rd32(CPU *c, u32 a) {
    u8 *p = rptr(c, a);
    if (c->r_cnt) rmark(c, a, 4);
    if (c->f_cnt) fmark(c, a, 4);
    if (p) return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3];
    return slow_rd(c, a, 4);
}
static inline u32 rd16(CPU *c, u32 a) {
    u8 *p = rptr(c, a);
    if (c->r_cnt) rmark(c, a, 2);
    if (c->f_cnt) fmark(c, a, 2);
    if (p) return ((u32)p[0] << 8) | p[1];
    return slow_rd(c, a, 2);
}
static inline u32 rd8(CPU *c, u32 a) {
    u8 *p = rptr(c, a);
    if (c->r_cnt) rmark(c, a, 1);
    if (c->f_cnt) fmark(c, a, 1);
    if (p) return p[0];
    return slow_rd(c, a, 1);
}
static inline void wr32(CPU *c, u32 a, u32 v) {
    u8 *p = wptr(c, a);
    if (c->w_cnt) wmark(c, a, 4);
    if (p) { p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v; return; }
    slow_wr(c, a, 4, v);
}
static inline void wr16(CPU *c, u32 a, u32 v) {
    u8 *p = wptr(c, a);
    if (c->w_cnt) wmark(c, a, 2);
    if (p) { p[0] = (u8)(v >> 8); p[1] = (u8)v; return; }
    slow_wr(c, a, 2, v & 0xFFFF);
}
static inline void wr8(CPU *c, u32 a, u32 v) {
    u8 *p = wptr(c, a);
    if (c->w_cnt) wmark(c, a, 1);
    if (p) { p[0] = (u8)v; return; }
    slow_wr(c, a, 1, v & 0xFF);
}

/* ------------------------------------------------------------------ helpers */
static inline u32 mask_(u32 mb, u32 me) {
    if (mb <= me) return (M32 >> mb) & (M32 << (31 - me));
    return (M32 >> mb) | (M32 << (31 - me));
}
static inline u32 rotl(u32 x, u32 n) { n &= 31; return n ? (x << n) | (x >> (32 - n)) : x; }
static inline void setcr0(CPU *c, u32 v) {
    u32 x = (v & 0x80000000u) ? 8 : (v ? 4 : 2);
    if (c->xer & SO) x |= 1;
    c->cr = (c->cr & 0x0FFFFFFFu) | (x << 28);
}
static inline void cmpf(CPU *c, u32 bf, int lt, int gt) {
    u32 x = lt ? 8 : (gt ? 4 : 2), sh = 28 - 4 * bf;
    if (c->xer & SO) x |= 1;
    c->cr = (c->cr & ~(0xFu << sh)) | (x << sh);
}
static inline double D(u64 b) { double d; memcpy(&d, &b, 8); return d; }
static inline u64 Q(double d) { u64 b; memcpy(&b, &d, 8); return b; }
static inline double to_single(double x) { volatile float f = (float)x; return (double)f; }
static inline double fdivp(double a, double b) {
    if (b == 0.0) {
        if (a != a || a == 0.0) return D(0x7FF8000000000000ull);       /* Python math.nan */
        return copysign(INFINITY, a) * copysign(1.0, b);
    }
    return a / b;
}
static inline u32 f2u(float f) { u32 u; memcpy(&u, &f, 4); return u; }
static inline float u2f(u32 u) { float f; memcpy(&f, &u, 4); return f; }

static u32 vector(CPU *c, u32 off) {
    if (c->msr & IP) {
        u32 bbc = c->spr[560];
        if (off == V_EXT && (bbc & 0x800))
            return (c->spr[529] & 0xFFFFF800u) + (sivec(c) >> 24) * 2;
        if (bbc & 0x1000) {
            static const u32 oe[4] = {0, 0x10000, 0x80000, 0x3FE000};
            u32 isb = ((c->immr_lo >> 1) & 7) * 0x400000u;
            return isb + oe[(bbc >> 6) & 3] + (off >> 8) * 8;
        }
        return 0xFFF00000u + off;
    }
    return off;
}
static u32 exception(CPU *c, u32 off, u32 srr0) {
    c->exc_count++; c->last_exc_vec = off; c->last_exc_srr0 = srr0;
    c->srr0 = srr0;
    c->srr1 = c->msr & 0x0000FF73u;
    c->msr &= (ME | IP);
    return vector(c, off);
}

static u32 mfspr(CPU *c, u32 n) {
    switch (n) {
    case 1: return c->xer; case 8: return c->lr; case 9: return c->ctr;
    case 22: return decv(c); case 26: return c->srr0; case 27: return c->srr1;
    case 272: case 273: case 274: case 275: return c->sprg[n - 272];
    case 268: case 284: return (u32)tbv(c);
    case 269: case 285: return (u32)(tbv(c) >> 32);
    case 287: return 0x00020020u;
    case 638: return (c->partnum << 24) | (c->masknum << 16) | c->immr_lo;
    case 80: case 81: case 82: return 0;
    }
    return c->spr[n & 1023];
}
static void mtspr(CPU *c, u32 n, u32 v) {
    switch (n) {
    case 1: c->xer = v & 0xE000007Fu; break;
    case 8: c->lr = v; break;
    case 9: c->ctr = v; break;
    case 22: c->dec_val = v; c->dec_at = c->icount; break;
    case 26: c->srr0 = v; break;
    case 27: c->srr1 = v; break;
    case 272: case 273: case 274: case 275: c->sprg[n - 272] = v; break;
    case 80: c->msr |= EE | RI; break;
    case 81: c->msr = (c->msr & ~EE) | RI; break;
    case 82: c->msr &= ~(EE | RI); break;
    case 284: c->tb_base = (s64)((tbv(c) & ~(u64)M32) | v) - (s64)(c->icount / c->tb_div); break;
    case 285: c->tb_base = (s64)(((u64)v << 32) | (tbv(c) & M32)) - (s64)(c->icount / c->tb_div); break;
    case 638: c->immr_lo = v & 0x80E; break;
    default: c->spr[n & 1023] = v;
    }
}

/* ------------------------------------------------------------------ execute one */
#define FPGUARD() do { if (!(c->msr & FPB)) return exception(c, V_FPUNAVAIL, pc); } while (0)
#define UNIMPL() do { c->err = E_UNIMPL; c->err_ins = ins; c->err_pc = pc; return pc; } while (0)

static u32 bcx(CPU *c, u32 pc, u32 bo, u32 bi, u32 t, int lk) {
    if (!(bo & 4)) {
        c->ctr--;
        if ((c->ctr == 0) != ((bo >> 1) & 1)) { if (lk) c->lr = pc + 4; return pc + 4; }
    }
    if (!(bo & 16) && ((c->cr >> (31 - bi)) & 1) != ((bo >> 3) & 1)) { if (lk) c->lr = pc + 4; return pc + 4; }
    if (lk) c->lr = pc + 4;
    return t;
}

static inline void setfr(CPU *c, u32 rD, double v, int single, int rc) {
    if (single) v = to_single(v);
    c->f[rD] = Q(v);
    if (rc) c->cr = (c->cr & 0xF0FFFFFFu) | (((c->fpscr >> 28) & 0xF) << 24);
}

static u32 op31(CPU *c, u32 ins, u32 pc);
static u32 fpop(CPU *c, u32 ins, u32 pc, u32 op);

static u32 step(CPU *c, u32 pc) {
    u32 ins = rd32(c, pc);
    u32 op = ins >> 26, rD = (ins >> 21) & 31, rA = (ins >> 16) & 31, rB = (ins >> 11) & 31;
    s32 simm = (s32)(int16_t)(ins & 0xFFFF);
    u32 uimm = ins & 0xFFFF, *r = c->r;
    switch (op) {
    case 14: r[rD] = (rA ? r[rA] : 0) + (u32)simm; return pc + 4;
    case 15: r[rD] = (rA ? r[rA] : 0) + (uimm << 16); return pc + 4;
    case 12: case 13: {
        u64 t = (u64)r[rA] + (u32)simm;
        c->xer = t > M32 ? (c->xer | CA) : (c->xer & ~CA);
        r[rD] = (u32)t;
        if (op == 13) setcr0(c, r[rD]);
        return pc + 4;
    }
    case 8: {
        u64 t = (u64)(~r[rA]) + (u32)simm + 1;
        c->xer = t > M32 ? (c->xer | CA) : (c->xer & ~CA);
        r[rD] = (u32)t; return pc + 4;
    }
    case 7: r[rD] = (u32)((s64)(s32)r[rA] * simm); return pc + 4;
    case 11: cmpf(c, rD >> 2, (s32)r[rA] < simm, (s32)r[rA] > simm); return pc + 4;
    case 10: cmpf(c, rD >> 2, r[rA] < uimm, r[rA] > uimm); return pc + 4;
    case 24: r[rA] = r[rD] | uimm; return pc + 4;
    case 25: r[rA] = r[rD] | (uimm << 16); return pc + 4;
    case 26: r[rA] = r[rD] ^ uimm; return pc + 4;
    case 27: r[rA] = r[rD] ^ (uimm << 16); return pc + 4;
    case 28: r[rA] = r[rD] & uimm; setcr0(c, r[rA]); return pc + 4;
    case 29: r[rA] = r[rD] & (uimm << 16); setcr0(c, r[rA]); return pc + 4;
    case 20: case 21: case 23: {
        u32 mb = (ins >> 6) & 31, me = (ins >> 1) & 31, m = mask_(mb, me), v;
        if (op == 21) v = rotl(r[rD], rB) & m;
        else if (op == 20) v = (rotl(r[rD], rB) & m) | (r[rA] & ~m);
        else v = rotl(r[rD], r[rB] & 31) & m;
        r[rA] = v;
        if (ins & 1) setcr0(c, v);
        return pc + 4;
    }
    case 18: {
        s32 li = (s32)(ins & 0x03FFFFFCu);
        if (li & 0x02000000) li -= 0x04000000;
        if (ins & 1) c->lr = pc + 4;
        return (ins & 2) ? (u32)li : pc + (u32)li;
    }
    case 16: {
        s32 bd = (s32)(ins & 0xFFFC);
        if (bd & 0x8000) bd -= 0x10000;
        return bcx(c, pc, rD, rA, (ins & 2) ? (u32)bd : pc + (u32)bd, ins & 1);
    }
    case 19: {
        u32 xo = (ins >> 1) & 0x3FF;
        if (xo == 16) return bcx(c, pc, rD, rA, c->lr & ~3u, ins & 1);
        if (xo == 528) return bcx(c, pc, rD | 4, rA, c->ctr & ~3u, ins & 1);
        if (xo == 50) { c->msr = (c->msr & ~0xFF73u) | (c->srr1 & 0xFF73u); return c->srr0 & ~3u; }
        if (xo == 150) return pc + 4;
        if (xo == 0) {
            u32 sf = rA >> 2, df = rD >> 2, v = (c->cr >> (28 - 4 * sf)) & 0xF, sh = 28 - 4 * df;
            c->cr = (c->cr & ~(0xFu << sh)) | (v << sh); return pc + 4;
        }
        {
            u32 a = (c->cr >> (31 - rA)) & 1, b = (c->cr >> (31 - rB)) & 1, v, bit = 1u << (31 - rD);
            switch (xo) {
            case 257: v = a & b; break;
            case 129: v = a & (1 - b); break;
            case 289: v = 1 - (a ^ b); break;
            case 225: v = 1 - (a & b); break;
            case 33: v = 1 - (a | b); break;
            case 449: v = a | b; break;
            case 417: v = a | (1 - b); break;
            case 193: v = a ^ b; break;
            default: UNIMPL();
            }
            c->cr = v ? (c->cr | bit) : (c->cr & ~bit);
            return pc + 4;
        }
    }
    case 32: case 33: { u32 a = (rA ? r[rA] : 0) + (u32)simm; r[rD] = rd32(c, a); if (op & 1) r[rA] = a; return pc + 4; }
    case 34: case 35: { u32 a = (rA ? r[rA] : 0) + (u32)simm; r[rD] = rd8(c, a); if (op & 1) r[rA] = a; return pc + 4; }
    case 40: case 41: { u32 a = (rA ? r[rA] : 0) + (u32)simm; r[rD] = rd16(c, a); if (op & 1) r[rA] = a; return pc + 4; }
    case 42: case 43: { u32 a = (rA ? r[rA] : 0) + (u32)simm; r[rD] = (u32)(s32)(int16_t)rd16(c, a); if (op & 1) r[rA] = a; return pc + 4; }
    case 36: case 37: { u32 a = (rA ? r[rA] : 0) + (u32)simm; wr32(c, a, r[rD]); if (op & 1) r[rA] = a; return pc + 4; }
    case 38: case 39: { u32 a = (rA ? r[rA] : 0) + (u32)simm; wr8(c, a, r[rD] & 0xFF); if (op & 1) r[rA] = a; return pc + 4; }
    case 44: case 45: { u32 a = (rA ? r[rA] : 0) + (u32)simm; wr16(c, a, r[rD] & 0xFFFF); if (op & 1) r[rA] = a; return pc + 4; }
    case 48: case 49: case 50: case 51: case 52: case 53: case 54: case 55: {
        u32 a;
        FPGUARD();
        a = (rA ? r[rA] : 0) + (u32)simm;
        if (op < 50) c->f[rD] = Q((double)u2f(rd32(c, a)));
        else if (op < 52) { u32 hi = rd32(c, a), lo = rd32(c, a + 4); c->f[rD] = ((u64)hi << 32) | lo; }
        else if (op < 54) wr32(c, a, f2u((float)to_single(D(c->f[rD]))));
        else { wr32(c, a, (u32)(c->f[rD] >> 32)); wr32(c, a + 4, (u32)c->f[rD]); }
        if (op & 1) r[rA] = a;
        return pc + 4;
    }
    case 46: { u32 a = (rA ? r[rA] : 0) + (u32)simm, i; for (i = rD; i < 32; i++) { r[i] = rd32(c, a); a += 4; } return pc + 4; }
    case 47: { u32 a = (rA ? r[rA] : 0) + (u32)simm, i; for (i = rD; i < 32; i++) { wr32(c, a, r[i]); a += 4; } return pc + 4; }
    case 31: return op31(c, ins, pc);
    case 59: case 63: return fpop(c, ins, pc, op);
    case 17: return exception(c, V_SC, pc + 4);
    }
    UNIMPL();
}

static u32 op31(CPU *c, u32 ins, u32 pc) {
    u32 rD = (ins >> 21) & 31, rA = (ins >> 16) & 31, rB = (ins >> 11) & 31, rc = ins & 1;
    u32 xo = (ins >> 1) & 0x3FF, oe = xo & 0x200, xo9 = xo & 0x1FF, *r = c->r, v;
#define FIN(val) do { v = (val); if (rc) setcr0(c, v); return pc + 4; } while (0)
#define OVF(flag) do { if (flag) c->xer |= OV | SO; else c->xer &= ~OV; } while (0)
    switch (xo9) {
    case 266: case 10: case 138: case 202: case 234: case 40: case 8: case 136: case 200: case 232: {
        u32 A, Bv, cin, setca; u64 t;
        u32 ci = (c->xer & CA) ? 1 : 0;
        switch (xo9) {
        case 266: A = r[rA]; Bv = r[rB]; cin = 0; setca = 0; break;
        case 10: A = r[rA]; Bv = r[rB]; cin = 0; setca = 1; break;
        case 138: A = r[rA]; Bv = r[rB]; cin = ci; setca = 1; break;
        case 202: A = r[rA]; Bv = 0; cin = ci; setca = 1; break;
        case 234: A = r[rA]; Bv = M32; cin = ci; setca = 1; break;
        case 40: A = ~r[rA]; Bv = r[rB]; cin = 1; setca = 0; break;
        case 8: A = ~r[rA]; Bv = r[rB]; cin = 1; setca = 1; break;
        case 136: A = ~r[rA]; Bv = r[rB]; cin = ci; setca = 1; break;
        case 200: A = ~r[rA]; Bv = 0; cin = ci; setca = 1; break;
        default: A = ~r[rA]; Bv = M32; cin = ci; setca = 1; break;
        }
        t = (u64)A + Bv + cin; v = (u32)t; r[rD] = v;
        if (setca) c->xer = t > M32 ? (c->xer | CA) : (c->xer & ~CA);
        if (oe) OVF(((A ^ v) & (Bv ^ v)) & 0x80000000u);
        FIN(v);
    }
    case 104: v = (u32)(0u - r[rA]); r[rD] = v; if (oe) OVF(r[rA] == 0x80000000u); FIN(v);
    case 235: { s64 p = (s64)(s32)r[rA] * (s32)r[rB]; v = (u32)p; r[rD] = v; if (oe) OVF(p < -2147483648LL || p > 2147483647LL); FIN(v); }
    case 75: { s64 p = (s64)(s32)r[rA] * (s32)r[rB]; v = (u32)(p >> 32); r[rD] = v; FIN(v); }
    case 11: { u64 p = (u64)r[rA] * r[rB]; v = (u32)(p >> 32); r[rD] = v; FIN(v); }
    case 491: {
        s64 a = (s32)r[rA], b = (s32)r[rB]; int bad = b == 0 || (a == -2147483648LL && b == -1);
        if (bad) v = a < 0 ? M32 : 0;
        else { s64 q = (a < 0 ? -a : a) / (b < 0 ? -b : b); v = (u32)(((a < 0) == (b < 0)) ? q : -q); }
        r[rD] = v; if (oe) OVF(bad); FIN(v);
    }
    case 459: { u32 b = r[rB]; v = b ? r[rA] / b : 0; r[rD] = v; if (oe) OVF(b == 0); FIN(v); }
    }
    switch (xo) {
    case 28: FIN(r[rA] = r[rD] & r[rB]);
    case 60: FIN(r[rA] = r[rD] & ~r[rB]);
    case 444: FIN(r[rA] = r[rD] | r[rB]);
    case 412: FIN(r[rA] = r[rD] | ~r[rB]);
    case 316: FIN(r[rA] = r[rD] ^ r[rB]);
    case 124: FIN(r[rA] = ~(r[rD] | r[rB]));
    case 476: FIN(r[rA] = ~(r[rD] & r[rB]));
    case 284: FIN(r[rA] = ~(r[rD] ^ r[rB]));
    case 24: { u32 n = r[rB] & 63; FIN(r[rA] = n < 32 ? r[rD] << n : 0); }
    case 536: { u32 n = r[rB] & 63; FIN(r[rA] = n < 32 ? r[rD] >> n : 0); }
    case 792: case 824: {
        u32 n = xo == 792 ? (r[rB] & 63) : rB; s32 s = (s32)r[rD]; int lost;
        if (n >= 32) { v = s < 0 ? M32 : 0; lost = s < 0 && r[rD] != 0; }
        else { v = (u32)(s >> n); lost = s < 0 && (r[rD] & ((1u << n) - 1)) != 0; }
        c->xer = lost ? (c->xer | CA) : (c->xer & ~CA);
        r[rA] = v; FIN(v);
    }
    case 26: { u32 x = r[rD], n = 32; while (x) { n--; x >>= 1; } r[rA] = n; FIN(n); }
    case 922: FIN(r[rA] = (u32)(s32)(int16_t)r[rD]);
    case 954: FIN(r[rA] = (u32)(s32)(int8_t)r[rD]);
    case 0: cmpf(c, rD >> 2, (s32)r[rA] < (s32)r[rB], (s32)r[rA] > (s32)r[rB]); return pc + 4;
    case 32: cmpf(c, rD >> 2, r[rA] < r[rB], r[rA] > r[rB]); return pc + 4;
    /* indexed loads / stores */
    case 23: case 55: case 87: case 119: case 279: case 311: case 343: case 375:
    case 151: case 183: case 215: case 247: case 407: case 439: case 534: case 790: case 662: case 918: {
        u32 a = (rA ? r[rA] : 0) + r[rB];
        switch (xo) {
        case 23: case 55: r[rD] = rd32(c, a); break;
        case 87: case 119: r[rD] = rd8(c, a); break;
        case 279: case 311: r[rD] = rd16(c, a); break;
        case 343: case 375: r[rD] = (u32)(s32)(int16_t)rd16(c, a); break;
        case 151: case 183: wr32(c, a, r[rD]); break;
        case 215: case 247: wr8(c, a, r[rD] & 0xFF); break;
        case 407: case 439: wr16(c, a, r[rD] & 0xFFFF); break;
        case 534: { u32 x = rd32(c, a); r[rD] = (x >> 24) | ((x >> 8) & 0xFF00) | ((x << 8) & 0xFF0000) | (x << 24); break; }
        case 790: { u32 x = rd16(c, a); r[rD] = ((x >> 8) & 0xFF) | ((x & 0xFF) << 8); break; }
        case 662: { u32 x = r[rD]; wr32(c, a, (x >> 24) | ((x >> 8) & 0xFF00) | ((x << 8) & 0xFF0000) | (x << 24)); break; }
        case 918: { u32 x = r[rD] & 0xFFFF; wr16(c, a, ((x >> 8) & 0xFF) | ((x & 0xFF) << 8)); break; }
        }
        if (xo == 55 || xo == 119 || xo == 311 || xo == 375 || xo == 183 || xo == 247 || xo == 439) r[rA] = a;
        return pc + 4;
    }
    case 535: case 567: case 599: case 631: case 663: case 695: case 727: case 759: case 983: {
        u32 a;
        FPGUARD();
        a = (rA ? r[rA] : 0) + r[rB];
        if (xo == 535 || xo == 567) c->f[rD] = Q((double)u2f(rd32(c, a)));
        else if (xo == 599 || xo == 631) { u32 hi = rd32(c, a), lo = rd32(c, a + 4); c->f[rD] = ((u64)hi << 32) | lo; }
        else if (xo == 663 || xo == 695) wr32(c, a, f2u((float)to_single(D(c->f[rD]))));
        else if (xo == 727 || xo == 759) { wr32(c, a, (u32)(c->f[rD] >> 32)); wr32(c, a + 4, (u32)c->f[rD]); }
        else wr32(c, a, (u32)c->f[rD]);
        if (xo == 567 || xo == 631 || xo == 695 || xo == 759) r[rA] = a;
        return pc + 4;
    }
    case 597: case 725: {
        u32 nb = rB ? rB : 32, a = rA ? r[rA] : 0, reg = (rD - 1) & 31, i = 0;
        while (nb) {
            u32 sh;
            if (i == 0) { reg = (reg + 1) & 31; if (xo == 597) r[reg] = 0; }
            sh = 24 - 8 * i;
            if (xo == 597) r[reg] |= rd8(c, a) << sh;
            else wr8(c, a, (r[reg] >> sh) & 0xFF);
            a++; nb--; i = (i + 1) & 3;
        }
        return pc + 4;
    }
    case 339: c->pc = pc; r[rD] = mfspr(c, (rB << 5) | rA); return pc + 4;
    case 467: c->pc = pc; mtspr(c, (rB << 5) | rA, r[rD]); return pc + 4;
    case 371: { u64 t = tbv(c); r[rD] = (((rB << 5) | rA) == 269) ? (u32)(t >> 32) : (u32)t; return pc + 4; }
    case 83: r[rD] = c->msr; return pc + 4;
    case 146: c->msr = r[rD] & 0xFFFF; return pc + 4;
    case 19: r[rD] = c->cr; return pc + 4;
    case 144: {
        u32 fxm = (ins >> 12) & 0xFF, m = 0, i;
        for (i = 0; i < 8; i++) if (fxm & (0x80u >> i)) m |= 0xFu << (28 - 4 * i);
        c->cr = (c->cr & ~m) | (r[rD] & m); return pc + 4;
    }
    case 512: {
        u32 sh = 28 - 4 * (rD >> 2);
        c->cr = (c->cr & ~(0xFu << sh)) | ((c->xer >> 28) << sh);
        c->xer &= 0x0FFFFFFFu; return pc + 4;
    }
    case 598: case 854: case 982: case 86: case 54: case 278: case 246: case 470: case 1014:
        return pc + 4;
    }
    UNIMPL();
#undef FIN
#undef OVF
}

static u32 fpop(CPU *c, u32 ins, u32 pc, u32 op) {
    u32 rD = (ins >> 21) & 31, rA = (ins >> 16) & 31, rB = (ins >> 11) & 31, rC = (ins >> 6) & 31;
    u32 xo5 = (ins >> 1) & 31, xo = (ins >> 1) & 0x3FF, rc = ins & 1;
    int single = op == 59;
    u64 *fr = c->f;
    switch (xo5) {
    case 21: case 20: case 25: case 18: case 29: case 28: case 31: case 30: case 23: {
        double a = D(fr[rA]), b = D(fr[rB]), cc = D(fr[rC]), v;
        if (xo5 == 23 && single) break;
        FPGUARD();
        switch (xo5) {
        case 21: v = a + b; break;
        case 20: v = a - b; break;
        case 25: v = a * cc; break;
        case 18: v = fdivp(a, b); break;
        case 29: { volatile double p = a * cc; v = p + b; break; }
        case 28: { volatile double p = a * cc; v = p - b; break; }
        case 31: { volatile double p = a * cc; v = -(p + b); break; }
        case 30: { volatile double p = a * cc; v = -(p - b); break; }
        default: v = a >= 0 ? cc : b; break;
        }
        setfr(c, rD, v, single, rc);
        return pc + 4;
    }
    }
    if (single) UNIMPL();
    switch (xo) {
    case 0: case 32: {
        double a, b; u32 x, sh = 28 - 4 * (rD >> 2);
        FPGUARD();
        a = D(fr[rA]); b = D(fr[rB]);
        x = (a != a || b != b) ? 1 : (a < b ? 8 : (a > b ? 4 : 2));
        c->cr = (c->cr & ~(0xFu << sh)) | (x << sh);
        c->fpscr = (c->fpscr & ~0xF000u) | (x << 12);
        return pc + 4;
    }
    case 12: FPGUARD(); setfr(c, rD, to_single(D(fr[rB])), 0, rc); return pc + 4;
    case 14: case 15: {
        double x; u32 v;
        FPGUARD();
        x = D(fr[rB]);
        if (x != x) v = 0x80000000u;
        else if (xo == 14 ? x >= 2147483647.5 : x >= 2147483648.0) v = 0x7FFFFFFFu;
        else if (x < -2147483648.0) v = 0x80000000u;
        else {
            double i;
            if (xo == 15) i = trunc(x);
            else switch (c->fpscr & 3) {
                case 0: i = nearbyint(x); break;
                case 1: i = trunc(x); break;
                case 2: i = ceil(x); break;
                default: i = floor(x); break;
            }
            if (i > 2147483647.0) i = 2147483647.0;
            if (i < -2147483648.0) i = -2147483648.0;
            v = (u32)(s32)(s64)i;
        }
        fr[rD] = 0xFFF8000000000000ull | v;
        return pc + 4;
    }
    case 72: case 40: case 264: case 136: {
        u64 b;
        FPGUARD();
        b = fr[rB];
        if (xo == 40) b ^= 0x8000000000000000ull;
        else if (xo == 264) b &= 0x7FFFFFFFFFFFFFFFull;
        else if (xo == 136) b |= 0x8000000000000000ull;
        fr[rD] = b;
        if (rc) c->cr = (c->cr & 0xF0FFFFFFu) | (((c->fpscr >> 28) & 0xF) << 24);
        return pc + 4;
    }
    case 583: FPGUARD(); fr[rD] = 0xFFF8000000000000ull | c->fpscr; return pc + 4;
    case 38: case 70: {
        u32 bit = 1u << (31 - rD);
        FPGUARD();
        c->fpscr = xo == 38 ? (c->fpscr | bit) : (c->fpscr & ~bit);
        return pc + 4;
    }
    case 134: {
        u32 sh = 28 - 4 * (rD >> 2), imm = (ins >> 12) & 0xF;
        FPGUARD();
        c->fpscr = (c->fpscr & ~(0xFu << sh)) | (imm << sh);
        return pc + 4;
    }
    case 711: {
        u32 flm = (ins >> 17) & 0xFF, m = 0, i;
        FPGUARD();
        for (i = 0; i < 8; i++) if (flm & (0x80u >> i)) m |= 0xFu << (28 - 4 * i);
        c->fpscr = (c->fpscr & ~m) | ((u32)fr[rB] & m);
        return pc + 4;
    }
    }
    UNIMPL();
}

/* ------------------------------------------------------------------ API */
EXPORT CPU *cpu_new(u8 *flash, u8 *decram, u8 *dptram, u8 *calram, u8 *cs1, u8 *cs2, u8 *cs3,
                    u32 partnum, u32 masknum) {
    CPU *c = (CPU *)calloc(1, sizeof(CPU));
    c->flash = flash; c->decram = decram; c->dptram = dptram; c->calram = calram;
    c->cs1 = cs1; c->cs2 = cs2; c->cs3 = cs3;
    c->partnum = partnum; c->masknum = masknum;
    c->tb_div = 16; c->pit_tick = 716; c->pit_due = -1; c->event_at = ~(u64)0;
    c->pc = 0x100;
    c->tp_map = (u8 *)calloc(0x200000 / 32, 1);
    c->stop_map = (u8 *)calloc(0x200000 / 32, 1);
    return c;
}
EXPORT void cpu_free(CPU *c) {
    free(c->tp_map); free(c->stop_map); free(c->tp_buf); free(c->w_cnt); free(c->w_first); free(c->w_last);
    free(c->r_cnt); free(c->r_last); free(c->f_cnt); free(c->f_pc); free(c->f_lr); free(c->f_skip);
    free(c->x_cnt); free(c);
}
/* Enable the RAM write map; returns the three arrays (count, first writer PC, last writer PC). */
EXPORT u32 *cpu_wmap(CPU *c, int which) {
    if (!c->w_cnt) {
        c->w_cnt = (u32 *)calloc(WMAP_N, 4); c->w_first = (u32 *)calloc(WMAP_N, 4); c->w_last = (u32 *)calloc(WMAP_N, 4);
    }
    if (which >= 3 && !c->r_cnt) { c->r_cnt = (u32 *)calloc(WMAP_N, 4); c->r_last = (u32 *)calloc(WMAP_N, 4); }
    switch (which) { case 0: return c->w_cnt; case 1: return c->w_first; case 2: return c->w_last;
                     case 3: return c->r_cnt; default: return c->r_last; }
}
/* Enable the flash data-read map; returns count (0), last PC (1) or LR (2), 0x200000 each. */
EXPORT u32 *cpu_fmap(CPU *c, int which) {
    if (!c->f_cnt) {
        c->f_cnt = (u32 *)calloc(0x200000, 4); c->f_pc = (u32 *)calloc(0x200000, 4);
        c->f_lr = (u32 *)calloc(0x200000, 4); c->f_skip = (u8 *)calloc(0x200000 / 32, 1);
    }
    return which == 0 ? c->f_cnt : which == 1 ? c->f_pc : c->f_lr;
}
/* Enable the execution map: 0x80000 counts, index = (pc & 0x1FFFFF) / 4 (saturating). It only
   counts; it changes nothing the program sees. */
EXPORT u32 *cpu_xmap(CPU *c) {
    if (!c->x_cnt) c->x_cnt = (u32 *)calloc(0x80000, 4);
    return c->x_cnt;
}
/* Exclude a reading PC (e.g. the background checksum loop) from the flash read map. */
EXPORT void cpu_fmap_skip(CPU *c, u32 pc) {
    u32 w = (pc & 0x1FFFFF) >> 2;
    if (c->f_skip) c->f_skip[w >> 3] |= (u8)(1 << (w & 7));
}
EXPORT void cpu_set_callbacks(CPU *c, rd_fn rd, wr_fn wr) { c->rd = rd; c->wr = wr; }
EXPORT u32 cpu_sizeof(void) { return (u32)sizeof(CPU); }
EXPORT u32 *cpu_trace(CPU *c) { return c->trace; }
EXPORT u32 cpu_tpos(CPU *c) { return c->tpos; }
EXPORT u32 cpu_spr_get(CPU *c, u32 n) { return c->spr[n & 1023]; }
EXPORT u32 cpu_tb32(CPU *c) { return (u32)tbv(c); }
EXPORT u32 cpu_dec(CPU *c) { return decv(c); }
EXPORT void cpu_set_point(CPU *c, u32 pc, int kind, int on) {
    u8 *m = kind ? c->stop_map : c->tp_map;
    u32 w = (pc & 0x1FFFFF) >> 2;
    if (on) m[w >> 3] |= (u8)(1 << (w & 7)); else m[w >> 3] &= (u8)~(1 << (w & 7));
}
EXPORT u32 *cpu_tp_buffer(CPU *c, u32 cap) {
    free(c->tp_buf); c->tp_buf = (u32 *)calloc((size_t)cap * 4, 4); c->tp_cap = cap; c->tp_len = 0;
    return c->tp_buf;
}
EXPORT u32 cpu_tp_len(CPU *c) { return c->tp_len; }
EXPORT void cpu_tp_clear(CPU *c) { c->tp_len = 0; }

static u32 chunk_end(CPU *c, u32 pc) {
    if (c->msr & EE) {
        if ((decv(c) & 0x80000000u) && !c->dec_seen) { c->dec_seen = 1; pc = exception(c, V_DEC, pc); }
        else if (pending(c)) pc = exception(c, V_EXT, pc);
    }
    if (!(decv(c) & 0x80000000u)) c->dec_seen = 0;
    return pc;
}
/* After E_EVENT the Python models run, then this finishes the chunk (interrupt checks). */
EXPORT void cpu_chunk_end(CPU *c) { c->pc = chunk_end(c, c->pc); }

/* Run about n instructions in chunks of 32 (as PPC.run). Returns OK, E_UNIMPL, E_STOP (a stop
   point was reached; pc = that instruction, not executed, icount not advanced for the chunk)
   or E_CB (a Python callback raised or asked to stop). */
EXPORT int cpu_run(CPU *c, u64 n) {
    u64 end = c->icount + n;
    u32 pc = c->pc;
    c->err = OK;
    while (c->icount < end) {
        int k;
        for (k = 0; k < 32; k++) {
            if (pc < 0x200000u || (pc >= 0x400000u && pc < 0x600000u)) {
                u32 w = (pc & 0x1FFFFF) >> 2;
                if (c->stop_map[w >> 3] & (1 << (w & 7))) { c->pc = pc; return E_STOP; }
                if (c->x_cnt && c->x_cnt[w] != 0xFFFFFFFFu) c->x_cnt[w]++;
                if ((c->tp_map[w >> 3] & (1 << (w & 7))) && c->tp_len < c->tp_cap) {
                    u32 *e = c->tp_buf + 4 * c->tp_len++;
                    e[0] = pc; e[1] = (u32)c->icount; e[2] = c->r[3]; e[3] = c->lr;
                }
            }
            c->trace[c->tpos++ & (NTRACE - 1)] = pc;
            c->pc = pc;
            pc = step(c, pc);
            if (c->err) { c->pc = pc; return (int)c->err; }
            if (c->cb_error || c->stop_req) { c->pc = pc; c->stop_req = 0; return E_CB; }
        }
        c->icount += 32;
        if (c->icount >= c->event_at) { c->pc = pc; return E_EVENT; }   /* then cpu_chunk_end */
        pc = chunk_end(c, pc);
    }
    c->pc = pc;
    return OK;
}
