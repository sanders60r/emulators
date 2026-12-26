/* sh7058hw.c: SH7058 on-chip peripherals in C, a line-for-line port of the clocked models in
 * periph.py (INTC, DMAC, WDT, CMT, SCI, A/D, ATU-II). periph.py stays the reference; with
 * lockstep.py --hw the two are run side by side and compared.
 *
 * Included by sh2core.c (it needs the CPU's bus functions). Register access follows periph.py:
 * a model answers an access only when its first byte is one of its registers, and accesses
 * that cover part of a register, or several registers, are split byte by byte as periph.Regs
 * does. What no C model answers goes back to the Python bus (ports, stubs, HCAN area).
 *
 * The board stays in Python, reached by one event callback:
 *   EV_TX (channel, byte)       SCI byte sent: appended to periph.SCI.tx
 *   EV_SYNC (channel, byte)     clocked synchronous SCI: the byte received (Board.sci_exchange)
 *   EV_RESET (manual?, 0)       WDT reset (Bus.on_reset, which resets the CPU)
 *   EV_NMI (0, 0)               NMI pin level for ICR (Board.nmi)
 *   EV_AN (channel, 0)          analog input value (Board.analog, counted in Board.seen)
 */
#include <math.h>
enum { EV_TX = 1, EV_SYNC = 2, EV_RESET = 3, EV_NMI = 4, EV_AN = 5 };

#define IO0 0xFFFFE400u
#define STUB0 0xFFFFC000u           /* the on-chip peripheral area (manual table 9.3) */
#define NIO 0x4000u                 /* counters and the stub store cover STUB0-0xFFFFFFFF */
#define NACC 64
#define NTIMED 32

#define CAN_RXQ 64
#define CAN_TXQ 256
#define CAN_RXF 99
#define CAN_FRAME_PCLK 4400        /* 110 bits at 500 kbit/s, P phi 20 MHz */
#define OLOG 65536
enum { IN_TI10 = 1, IN_TI0A = 2, IN_TI0B = 4, IN_TI0C = 8, IN_TI0D = 16, IN_TI9A = 32 };  /* TI9A-F: IN_TI9A << 0..5 */
typedef struct { u32 id, ext, len, pad; u8 data[8]; } CanFrame;

/* Shared with Python (sh2fast.HW): keep the two layouts the same. */
struct HW {
    /* INTC */
    u32 ipr[12], icr, isr;
    /* DMAC */
    u32 sar[4], dar[4], tcr[4], chcr[4], dmaor;
    /* WDT */
    u32 tcsr, tcnt, rstcsr, pad0;
    /* CMT */
    u32 cmstr, ccsr[2], ccnt[2], ccor[2], pad1;
    /* SCI */
    u32 smr[5], brr[5], scr[5], tdr[5], ssr[5], rdr[5], sdcr[5], last_tx[5];
    s64 sbusy[5];
    u32 rxq[5][64]; u32 rx_head[5], rx_tail[5];
    /* A/D */
    u32 addr[32], acsr[3], acr[3]; s64 abusy[3]; u8 aother[0x80];
    /* I/O ports: A B C D E F G H J K L */
    u32 dr[11], ior[11], pother[0x30];
    u32 pins[11];                 /* the board's pin levels (Board.pins) */
    u32 ntimed, timed_pos;
    struct { u64 t; u32 port, bit, level, pad; } timed[NTIMED];   /* Board.timed, port pins only */
    u64 timed_at[NTIMED];         /* icount when each timed change was applied (Board.seen) */
    u64 seen_pin[11][16][2];      /* Board.seen ('PA13', level) */
    /* ATU-II */
    u8 mem[0x700];
    u64 acc[NACC];
    u64 wacc, cacc[2];
    /* counters, reported by sh7058.py */
    u64 now;                      /* icount at the last peripheral tick (Board.now) */
    u64 taken[256];
    u64 dma_auto[4], dma_periph[4];
    u64 wdt_interval, wdt_watchdog, wdt_bytew;
    u64 cmt_matches[2];
    u64 ad_trig[3];
    u64 cs1_r, cs1_w;
    u64 io_r[NIO], io_w[NIO];     /* accesses answered here, by start address (from STUB0) */
    u8 stub[NIO];                 /* registers no model answers: kept as written (sh7058.Bus.io
                                     and the rest of 0xFFFFC000-0xFFFFE3FF) */
    u32 stubs_on, pad2;
    /* HCAN-II, channels 0 and 1 (periph.HCAN) */
    u8 cmem[2][0x800];
    u32 mcr[2], irr[2], imr[2], txpr[2], txack[2], aback[2], rxpr[2], rfpr[2], mbimr[2], umsr[2];
    s64 cbusy[2]; s32 inflight[2];          /* -1 none, 0-31 transmit mailbox, CAN_RXF a received frame */
    CanFrame cin[2];
    CanFrame crx[2][CAN_RXQ]; u32 crx_head[2], crx_tail[2];
    CanFrame ctx[2][CAN_TXQ]; u32 ctx_head[2], ctx_tail[2];
    u64 cdropped[2], ctx_lost[2];
    /* engine wheel (engine.py): crank / cam signals into the timer inputs. Python sets the
       eng_* settings; the rest is state and counters. Routes: bit set of IN_* per signal. */
    u32 eng_on, eng_teeth, eng_missing, eng_ncam;
    u32 eng_route[4];                 /* 0 crank, 1-3 cams */
    u32 eng_ncamedge[3], eng_pad;
    double eng_rpm, eng_deg, eng_pclk_hz;
    double eng_camedge[3][16];        /* cam angles (0-720) where the signal toggles; low before the first */
    u32 eng_level[4];
    u64 eng_edges[4];
    u64 pclk_now, nc_until, agck, agckm, agck_last, agckm_last;
    u32 olog_n, olog_pad;             /* output event log: compare matches of channels 1-5, 8, 11 */
    struct { u64 t; u32 tsr, bit; double deg; } olog[OLOG];
};

static inline u32 fw(u32 old, u32 new_, u32 clr) { return (new_ & ~clr) | (old & new_ & clr); }
static inline u64 maskb(int nbytes) { return nbytes >= 8 ? ~0ull : ((1ull << (8 * nbytes)) - 1); }

/* ------------------------------------------------------------------ register tables */
enum { M_NONE, M_INTC, M_DMAC, M_WDT, M_CMT, M_SCI, M_AD, M_ATU, M_PORT, M_CAN };
static int model_of(u32 a) {
    if (a >= 0xFFFFED00u && a < 0xFFFFED1Cu) return M_INTC;
    if (a >= 0xFFFFECB0u && a < 0xFFFFED00u) return M_DMAC;
    if (a >= 0xFFFFEC10u && a < 0xFFFFEC14u) return M_WDT;
    if (a >= 0xFFFFF710u && a < 0xFFFFF720u) return M_CMT;
    if (a >= 0xFFFFF000u && a < 0xFFFFF028u) return M_SCI;
    if (a >= 0xFFFFF800u && a < 0xFFFFF880u) return M_AD;
    if (a >= 0xFFFFF400u && a < 0xFFFFF700u) return M_ATU;
    if (a >= 0xFFFFF720u && a < 0xFFFFF780u) return M_PORT;
    if (a >= 0xFFFFD000u && a < 0xFFFFE000u) return M_CAN;
    return M_NONE;
}
/* periph.PORTS: data register, IO register, in the order A B C D E F G H J K L */
static const u32 PORT_DR[11] = {0xFFFFF726u, 0xFFFFF738u, 0xFFFFF73Eu, 0xFFFFF746u, 0xFFFFF754u, 0xFFFFF74Eu,
                                0xFFFFF764u, 0xFFFFF72Cu, 0xFFFFF76Cu, 0xFFFFF778u, 0xFFFFF75Eu};
static const u32 PORT_IOR[11] = {0xFFFFF720u, 0xFFFFF730u, 0xFFFFF73Au, 0xFFFFF740u, 0xFFFFF750u, 0xFFFFF748u,
                                 0xFFFFF760u, 0xFFFFF728u, 0xFFFFF766u, 0xFFFFF770u, 0xFFFFF756u};
static const u32 AD_BASE[3] = {0xFFFFF800u, 0xFFFFF820u, 0xFFFFF840u};
static const u32 AD_FIRST[3] = {0, 12, 24}, AD_NCH[3] = {12, 12, 8};
static const u32 AD_CSR[3] = {0xFFFFF818u, 0xFFFFF838u, 0xFFFFF858u}, AD_VEC[3] = {190, 194, 196};

/* register at a for the Regs-style models: id, start, size; -1 = none */
static int find(int m, u32 a, u32 *st, u32 *sz) {
    u32 o, k, u;
    switch (m) {
    case M_INTC:
        if (a < 0xFFFFED18u) { o = (a - 0xFFFFED00u) / 2; *st = 0xFFFFED00u + 2 * o; *sz = 2; return (int)o; }
        if (a < 0xFFFFED1Au) { *st = 0xFFFFED18u; *sz = 2; return 12; }
        *st = 0xFFFFED1Au; *sz = 2; return 13;
    case M_DMAC:
        if (a < 0xFFFFECB2u) { *st = 0xFFFFECB0u; *sz = 2; return 16; }
        if (a < 0xFFFFECC0u) return -1;
        o = a - 0xFFFFECC0u; *st = 0xFFFFECC0u + (o & ~3u); *sz = 4; return (int)(o >> 2);  /* 4*ch + reg */
    case M_CMT:
        if (a < 0xFFFFF712u) { *st = 0xFFFFF710u; *sz = 2; return 0; }
        if (a >= 0xFFFFF71Eu) return -1;
        o = a - 0xFFFFF712u; k = o / 6; u = (o % 6) / 2;
        *st = 0xFFFFF712u + 6 * k + 2 * u; *sz = 2; return (int)(1 + 3 * k + u);
    case M_SCI:
        o = a - 0xFFFFF000u; if ((o & 7) == 7) return -1;
        *st = a; *sz = 1; return (int)o;
    case M_AD:
        for (u = 0; u < 3; u++) {
            if (a >= AD_BASE[u] && a < AD_BASE[u] + 2 * AD_NCH[u]) {
                o = (a - AD_BASE[u]) / 2; *st = AD_BASE[u] + 2 * o; *sz = 2; return (int)(AD_FIRST[u] + o);
            }
            if (a == AD_CSR[u]) { *st = a; *sz = 1; return 32 + (int)u; }
            if (a == AD_CSR[u] + 1) { *st = a; *sz = 1; return 35 + (int)u; }
        }
        *st = a; *sz = 1; return 64 + (int)(a - 0xFFFFF800u);
    case M_PORT:
        *st = a & ~1u; *sz = 2;
        for (u = 0; u < 11; u++) { if (*st == PORT_DR[u]) return (int)u; if (*st == PORT_IOR[u]) return 16 + (int)u; }
        return 32 + (int)((*st - 0xFFFFF720u) / 2);
    }
    return -1;
}

static void dmac_run(CPU *c);
static void ad_start(HW *h, u32 u);
static u32 can_irr(HW *h, int c);

/* Board.port: apply timed pin changes that are due, count the input bits read, give the levels */
static u32 board_port(HW *h, int p, u32 mask) {
    int b;
    while (h->timed_pos < h->ntimed && h->timed[h->timed_pos].t <= h->now) {
        u32 k = h->timed_pos++; u32 pp = h->timed[k].port, bit = h->timed[k].bit;
        h->pins[pp] = (h->pins[pp] & ~(1u << bit)) | ((h->timed[k].level & 1) << bit);
        h->timed_at[k] = h->now;
    }
    for (b = 0; b < 16; b++) if (mask >> b & 1) h->seen_pin[p][b][h->pins[p] >> b & 1]++;
    return h->pins[p];
}

static u32 reg_get(CPU *c, int m, int id) {
    HW *h = c->hw;
    switch (m) {
    case M_PORT:
        if (id < 16) { u32 ior = h->ior[id]; return (h->dr[id] & ior) | (board_port(h, id, ~ior & 0xFFFF) & ~ior & 0xFFFF); }
        if (id < 32) return h->ior[id - 16];
        return h->pother[id - 32];
    case M_INTC:
        if (id < 12) return h->ipr[id];
        if (id == 12) return ((c->ev(EV_NMI, 0, 0) & 1) << 15) | (h->icr & 0x01FF);
        return h->isr;
    case M_DMAC:
        if (id == 16) return h->dmaor;
        switch (id & 3) { case 0: return h->sar[id >> 2]; case 1: return h->dar[id >> 2]; case 2: return h->tcr[id >> 2]; default: return h->chcr[id >> 2]; }
    case M_CMT:
        if (id == 0) return h->cmstr;
        { int k = (id - 1) / 3, r = (id - 1) % 3; return r == 0 ? h->ccsr[k] : r == 1 ? h->ccnt[k] : h->ccor[k]; }
    case M_SCI: {
        int ch = id >> 3, r = id & 7;
        switch (r) { case 0: return h->smr[ch]; case 1: return h->brr[ch]; case 2: return h->scr[ch]; case 3: return h->tdr[ch];
                     case 4: return h->ssr[ch]; case 5: return h->rdr[ch]; default: return h->sdcr[ch]; }
    }
    case M_AD:
        if (id < 32) return h->addr[id];
        if (id < 35) return h->acsr[id - 32];
        if (id < 38) return h->acr[id - 35];
        return h->aother[id - 64];
    }
    return 0;
}

static u32 sci_char_time(HW *h, int ch) {
    u32 n = h->smr[ch] & 3, p4 = 1u << (2 * n);
    if (!(h->smr[ch] & 0x80)) return 10u * 64u * p4 * (h->brr[ch] + 1) / 2;
    return 8u * 4u * p4 * (h->brr[ch] + 1);
}

/* returns 0 when the register is read only (periph.py: no put) */
static int reg_put(CPU *c, int m, int id, u32 v) {
    HW *h = c->hw;
    switch (m) {
    case M_PORT:
        if (id < 16) h->dr[id] = v; else if (id < 32) h->ior[id - 16] = v; else h->pother[id - 32] = v;
        return 1;
    case M_INTC:
        if (id < 12) h->ipr[id] = v;
        else if (id == 12) h->icr = v & 0x01FF;
        else h->isr = h->isr & v & 0xFF;
        return 1;
    case M_DMAC:
        if (id == 16) { h->dmaor = fw(h->dmaor, v & 0x7, 0x6); dmac_run(c); return 1; }
        {
            int ch = id >> 2;
            switch (id & 3) {
            case 0: h->sar[ch] = v; break;
            case 1: h->dar[ch] = v; break;
            case 2: h->tcr[ch] = v & 0xFFFFFF; break;
            default: {
                u32 mask = 0x001F333Fu | (ch == 3 ? 0x10000000u : 0) | (ch == 2 ? 0x01000000u : 0);
                h->chcr[ch] = fw(h->chcr[ch], v & mask, 0x2); dmac_run(c);
            }
            }
        }
        return 1;
    case M_CMT:
        if (id == 0) { h->cmstr = v & 3; return 1; }
        {
            int k = (id - 1) / 3, r = (id - 1) % 3;
            if (r == 0) h->ccsr[k] = fw(h->ccsr[k], v & 0xC3, 0x80);
            else if (r == 1) h->ccnt[k] = v;
            else h->ccor[k] = v;
        }
        return 1;
    case M_SCI: {
        int ch = id >> 3, r = id & 7;
        switch (r) {
        case 0: h->smr[ch] = v; break;
        case 1: h->brr[ch] = v; break;
        case 2: h->scr[ch] = v; break;
        case 3: h->tdr[ch] = v; break;
        case 4: {
            u32 old = h->ssr[ch];
            h->ssr[ch] = (old & 0x06) | (v & 0x01) | (old & v & 0xF8);
            if ((old & 0x80) && !(v & 0x80) && (h->scr[ch] & 0x20)) {
                c->ev(EV_TX, (u32)ch, h->tdr[ch]); h->last_tx[ch] = h->tdr[ch];
                h->ssr[ch] &= ~0x04u & 0xFF;
                h->sbusy[ch] = sci_char_time(h, ch);
            }
            break;
        }
        case 5: return 0;
        default: h->sdcr[ch] = (v & 0xFD) | 2;
        }
        return 1;
    }
    case M_AD:
        if (id < 32) return 0;
        if (id < 35) { h->acsr[id - 32] = fw(h->acsr[id - 32], v, 0x80); return 1; }
        if (id < 38) {
            u32 u = (u32)(id - 35); int start = (v & 0x20) && !(h->acr[u] & 0x20);
            h->acr[u] = (v & 0xF0) | 0x0F;
            if (start) ad_start(h, u);
            return 1;
        }
        h->aother[id - 64] = (u8)v; return 1;
    }
    return 0;
}

/* periph.Regs.rd / wr */
static u32 regs_rd(CPU *c, int m, u32 a, int n) {
    u64 out = 0; int i = 0;
    while (i < n) {
        u32 st, sz; int id = find(m, a + i, &st, &sz), take, shift;
        u64 v;
        if (id < 0 || model_of(a + i) != m) { out <<= 8; i++; continue; }
        v = reg_get(c, m, id) & maskb((int)sz);
        take = (int)(sz - (a + i - st)); if (take > n - i) take = n - i;
        shift = 8 * (int)(st + sz - (a + i) - take);
        out = (out << (8 * take)) | ((v >> shift) & maskb(take));
        i += take;
    }
    return (u32)out;
}
static void regs_wr(CPU *c, int m, u32 a, int n, u32 v) {
    int i = 0;
    while (i < n) {
        u32 st, sz, off; int id = find(m, a + i, &st, &sz), take; u64 part;
        if (id < 0 || model_of(a + i) != m) { i++; continue; }
        off = a + i - st; take = (int)(sz - off); if (take > n - i) take = n - i;
        part = ((u64)v >> (8 * (n - i - take))) & maskb(take);
        if ((u32)take == sz) reg_put(c, m, id, (u32)part);
        else {
            /* read-modify-write the rest, unless read only (periph.Regs skips registers without put) */
            u64 cur = reg_get(c, m, id) & maskb((int)sz);
            int sh = 8 * (int)(sz - off - take); u64 mk = maskb(take) << sh;
            if (!(m == M_SCI && (id & 7) == 5) && !(m == M_AD && id < 32))
                reg_put(c, m, id, (u32)((cur & ~mk) | (part << sh)));
        }
        i += take;
    }
}

/* ------------------------------------------------------------------ WDT */
static const u32 WDT_DIV[8] = {2, 64, 128, 256, 512, 1024, 4096, 8192};
static u32 wdt_rd(HW *h, u32 a, int n) {
    u32 out = 0; int i;
    for (i = 0; i < n; i++) {
        u32 x = a + i, b = 0;
        if (x == 0xFFFFEC10u) b = h->tcsr; else if (x == 0xFFFFEC11u) b = h->tcnt;
        else if (x == 0xFFFFEC13u) b = h->rstcsr;
        out = (out << 8) | (b & 0xFF);
    }
    return out;
}
static void wdt_wr(HW *h, u32 a, int n, u32 v) {
    u32 hi = v >> 8, lo = v & 0xFF;
    if (n != 2) { h->wdt_bytew++; return; }
    if (a == 0xFFFFEC10u) {
        if (hi == 0x5A) h->tcnt = lo;
        else if (hi == 0xA5) {
            h->tcsr = fw(h->tcsr, (lo & 0xE7) | 0x18, 0x80);
            if (!(h->tcsr & 0x20)) h->tcnt = 0;
        }
    } else if (a == 0xFFFFEC12u) {
        if (hi == 0xA5 && lo == 0) h->rstcsr &= 0x7F;
        else if (hi == 0x5A) h->rstcsr = (h->rstcsr & 0x80) | (lo & 0x60) | 0x1F;
    }
}
static void wdt_tick(CPU *c, u32 pclk) {
    HW *h = c->hw; u32 d; u64 inc, t;
    if (!(h->tcsr & 0x20)) return;
    h->wacc += pclk; d = WDT_DIV[h->tcsr & 7];
    if (h->wacc < d) return;
    inc = h->wacc / d; h->wacc %= d;
    t = h->tcnt + inc;
    if (t > 0xFF) {
        h->tcnt = (u32)(t & 0xFF);
        if (h->tcsr & 0x40) {
            h->rstcsr |= 0x80; h->wdt_watchdog++;
            if (h->rstcsr & 0x40) c->ev(EV_RESET, (h->rstcsr & 0x20) ? 1 : 0, 0);
            else { h->tcnt = 0; h->tcsr &= ~0x20u & 0xFF; }
        } else { h->tcsr |= 0x80; h->wdt_interval++; }
    } else h->tcnt = (u32)t;
}

/* ------------------------------------------------------------------ CMT */
static const u32 CMT_DIV[4] = {8, 32, 128, 512};
static void cmt_tick(HW *h, u32 pclk) {
    int k;
    for (k = 0; k < 2; k++) {
        u32 d; u64 inc, cnt, cor, P, total, hits;
        if (!(h->cmstr >> k & 1)) continue;
        h->cacc[k] += pclk; d = CMT_DIV[h->ccsr[k] & 3];
        if (h->cacc[k] < d) continue;
        inc = h->cacc[k] / d; h->cacc[k] %= d;
        cnt = h->ccnt[k]; cor = h->ccor[k];
        if (cnt > cor) {
            u64 dd = 0x10000 - cnt;
            if (inc < dd) { h->ccnt[k] = (u32)(cnt + inc); continue; }
            inc -= dd; cnt = 0;
        }
        P = cor + 1; total = cnt + inc;
        hits = (total + 1) / P - (cnt + 1) / P;
        h->ccnt[k] = (u32)(total % P);
        if (hits) { h->ccsr[k] |= 0x80; h->cmt_matches[k] += hits; }
    }
}

/* ------------------------------------------------------------------ SCI */
static void sci_tick(CPU *c, u32 pclk) {
    HW *h = c->hw; int ch;
    for (ch = 0; ch < 5; ch++) {
        if (h->sbusy[ch]) {
            h->sbusy[ch] -= pclk;
            if (h->sbusy[ch] <= 0) {
                h->sbusy[ch] = 0; h->ssr[ch] |= 0x84;
                if ((h->smr[ch] & 0x80) && (h->scr[ch] & 0x10)) {
                    if (h->ssr[ch] & 0x40) h->ssr[ch] |= 0x20;
                    else { h->rdr[ch] = c->ev(EV_SYNC, (u32)ch, h->last_tx[ch]) & 0xFF; h->ssr[ch] |= 0x40; }
                }
            }
        }
        if ((h->scr[ch] & 0x10) && !(h->ssr[ch] & 0x40) && h->rx_head[ch] != h->rx_tail[ch]) {
            h->rdr[ch] = h->rxq[ch][h->rx_head[ch]]; h->rx_head[ch] = (h->rx_head[ch] + 1) & 63; h->ssr[ch] |= 0x40;
        }
    }
}

/* ------------------------------------------------------------------ A/D */
static u32 ad_channels(HW *h, u32 u, u32 *list) {
    u32 cs = h->acsr[u], ch = cs & 0xF, mode = (cs >> 4) & 3, n, i;
    if (u == 2) { for (i = 0; i < 8; i++) list[i] = 24 + i; return 8; }
    if (mode == 0) { list[0] = AD_FIRST[u] + ch; return 1; }
    n = mode == 1 ? 4 : mode == 2 ? 8 : 12;
    for (i = 0; i < n; i++) list[i] = AD_FIRST[u] + i;
    return n;
}
static void ad_start(HW *h, u32 u) {
    u32 list[16]; h->abusy[u] = (s64)((h->acr[u] & 0x40) ? 134 : 266) * ad_channels(h, u, list);
}
static void ad_tick(CPU *c, u32 pclk) {
    HW *h = c->hw; u32 u, i, n, list[16];
    for (u = 0; u < 3; u++) {
        if (!h->abusy[u]) continue;
        h->abusy[u] -= pclk;
        if (h->abusy[u] > 0) continue;
        n = ad_channels(h, u, list);
        for (i = 0; i < n; i++) h->addr[list[i]] = (c->ev(EV_AN, list[i], 0) & 0x3FF) << 6;
        h->acsr[u] |= 0x80;
        if (((h->acsr[u] >> 4) & 3) && (h->acr[u] & 0x10)) ad_start(h, u);
        else { h->abusy[u] = 0; h->acr[u] &= ~0x20u & 0xFF; }
    }
}
static void ad_trigger(HW *h, u32 u) {
    h->ad_trig[u]++;
    if ((h->acr[u] & 0x80) && !(h->acr[u] & 0x20)) { h->acr[u] |= 0x20; ad_start(h, u); }
}

/* ------------------------------------------------------------------ DMAC */
static void dmac_run(CPU *c) {
    HW *h = c->hw; int ch;
    if (!(h->dmaor & 1) || (h->dmaor & 6)) return;
    for (ch = 0; ch < 4; ch++) {
        u32 cc = h->chcr[ch], ts, size, sm, dm, s, d, n, k; s32 ss, ds;
        if (!(cc & 1) || (cc & 2)) continue;
        if (((cc >> 16) & 0x1F) != 0x1F) { h->dma_periph[ch]++; continue; }
        ts = (cc >> 4) & 3; size = ts == 0 ? 1 : ts == 1 ? 2 : 4;
        sm = (cc >> 12) & 3; dm = (cc >> 8) & 3;
        ss = sm == 1 ? (s32)size : sm == 2 ? -(s32)size : 0;
        ds = dm == 1 ? (s32)size : dm == 2 ? -(s32)size : 0;
        n = h->tcr[ch] ? h->tcr[ch] : 0x1000000;
        s = h->sar[ch]; d = h->dar[ch];
        for (k = 0; k < n; k++) { wr(c, d, (int)size, rd(c, s, (int)size)); s += (u32)ss; d += (u32)ds; }
        h->sar[ch] = s; h->dar[ch] = d; h->tcr[ch] = 0;
        h->chcr[ch] |= 2; h->dma_auto[ch] += n;
    }
}

/* ------------------------------------------------------------------ ATU-II */
static inline u32 ag(HW *h, u32 a, int n) {
    const u8 *p = h->mem + (a & 0xFFF);
    return n == 4 ? ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3] : ((u32)p[0] << 8) | p[1];
}
static inline void as_(HW *h, u32 a, u64 v, int n) {
    u8 *p = h->mem + (a & 0xFFF);
    if (n == 4) { p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v; }
    else { p[0] = (u8)(v >> 8); p[1] = (u8)v; }
}
static inline void aflag(HW *h, u32 a, int bit) {
    u32 o = a & 0xFFF;
    as_(h, a, ag(h, a, 2) | (1u << bit), 2);
    if (h->eng_on && o != 0x42C && o != 0x69E && o != 0x6E8 && o != 0x522 && o != 0x5A2 && h->olog_n < OLOG) {   /* not 0, 6, 7 (PWM), 9, 10 */
        h->olog[h->olog_n].t = h->pclk_now; h->olog[h->olog_n].tsr = o; h->olog[h->olog_n].bit = (u32)bit;
        h->olog[h->olog_n].deg = h->eng_deg; h->olog_n++;
    }
}
static inline u64 counts(HW *h, int key, u32 pclk, u64 div) {
    u64 n; h->acc[key] += pclk; n = h->acc[key] / div; h->acc[key] %= div; return n;
}
static inline int passes(u64 old, u64 new_, u64 target, u64 period) {
    u64 t;
    if (new_ - old >= period) return 1;
    t = target > old ? target : target + period;
    return old < t && t <= new_;
}
typedef struct { u32 gr, tsr; int bit; } Cmp;
static void up_inc(HW *h, u32 a, u64 inc, const Cmp *cmp, int ncmp,
                   const u32 *clr, int nclr, u32 ovf_tsr, int ovf_bit, int bits) {
    u64 old, top, new_; int i, nb = bits / 8;
    if (!inc) return;
    old = ag(h, a, nb); top = 1ull << bits; new_ = old + inc;
    if (nclr) {
        u64 period = 0x10000;
        for (i = 0; i < nclr; i++) { u64 g = ag(h, clr[i], 2); if (i == 0 || g < period) period = g; }
        period += 1;
        if (old < period) {
            for (i = 0; i < ncmp; i++) {
                u64 gv = ag(h, cmp[i].gr, 2);
                if (gv < period && passes(old, new_, gv, period)) aflag(h, cmp[i].tsr, cmp[i].bit);
            }
            as_(h, a, new_ % period, nb);
            return;
        }
    }
    for (i = 0; i < ncmp; i++) if (passes(old, new_, ag(h, cmp[i].gr, 2), top)) aflag(h, cmp[i].tsr, cmp[i].bit);
    if (new_ >= top && ovf_tsr) aflag(h, ovf_tsr, ovf_bit);
    as_(h, a, new_ % top, nb);
}
/* counts this tick for a channel 1-5 clock select: internal phi / 2^n, or the TI10 clocks
   (CKSEL 1000 AGCK, 1001 AGCKM as the manual's table reads; TCLKA / TCLKB give nothing) */
static u64 clk_inc(HW *h, int key, u32 pclk, u64 p, u32 cks) {
    if (cks <= 5) return counts(h, key, pclk, p << cks);
    if (cks == 8) return h->agck - h->agck_last;
    if (cks == 9) return h->agckm - h->agckm_last;
    return 0;
}
static void up(HW *h, int key, u32 a, u32 pclk, u64 div, const Cmp *cmp, int ncmp,
               const u32 *clr, int nclr, u32 ovf_tsr, int ovf_bit, int bits) {
    up_inc(h, a, counts(h, key, pclk, div), cmp, ncmp, clr, nclr, ovf_tsr, ovf_bit, bits);
}
static inline int gr_compare(HW *h, u32 tior, int nib) { u32 v = (h->mem[tior & 0xFFF] >> (4 * nib)) & 7; return v >= 1 && v <= 3; }
static inline int cci(HW *h, u32 tior, int nib) { return (h->mem[tior & 0xFFF] >> (4 * nib + 3)) & 1; }
static inline u64 sel(u32 v) { return v <= 5 ? (1ull << v) : 0; }
enum { K0, K1A, K1B, K2A, K2B, K3, K4, K5, K6 = 8, K7 = 12, K8 = 16, K11 = 32, K10A = 33, K10C = 34 };

/* ---- channel 10 (TI10: the crank). As the manual's section 11.2.26 / 11.3.12 describe it:
   TI10 edge (TCR10 CKEG, noise canceler NCE / NCR10 at P/10): TCNT10B counts (CMF10B when it
   counts while equal to OCR10B); with STR10: ICR10A <- TCNT10A, ICF10A, TCNT10A <- 1, RLD10C <-
   ICR10A >> (5 + PIM) unless RLDEN, TCNT10G <- 0. TCNT10A counts at P / PSCR4 (OCR10A compare:
   CMF10A); TCNT10C counts down from RLD10C on the same clock, each reload is one AGCK1 pulse, which
   TCNT10G counts (GR10G compare: CMF10G). AGCKM (the corrected clock) is taken as AGCK1: the
   TCNT10D / E / F correction is not modelled. */
static void ti10_edge(HW *h, int rising) {
    u8 *m = h->mem; u32 tcr = m[0x6E4], ck = tcr & 3, b;
    if (!((rising && (ck & 1)) || (!rising && (ck & 2)))) return;
    if (tcr & 4) {
        if (h->pclk_now < h->nc_until) return;
        h->nc_until = h->pclk_now + 10ull * m[0x6E0];
    }
    b = m[0x6C4];
    if (b == m[0x6D8]) aflag(h, 0xF6E8, 2);
    m[0x6C4] = (u8)(b + 1);
    h->agck++;
    if (m[0x401] & 0x80) {
        u32 t = ag(h, 0xF6C0, 4);
        as_(h, 0xF6D0, t, 4); aflag(h, 0xF6E8, 1); as_(h, 0xF6C0, 1, 4);
        if (!(m[0x6E2] & 0x80)) as_(h, 0xF6DA, t >> (5 + ((m[0x6E2] >> 4) & 3)), 2);
        as_(h, 0xF6CE, 0, 2);
    }
}
static void ch10_tick(HW *h, u32 pclk) {
    u8 *m = h->mem; u64 inc, old, new_, c, rld, pulses = 0;
    if (!(m[0x401] & 0x80)) return;
    inc = counts(h, K10A, pclk, (m[0x40A] & 0x1F) + 1);
    if (!inc) return;
    old = ag(h, 0xF6C0, 4); new_ = old + inc;
    if (passes(old, new_, ag(h, 0xF6D4, 4), 1ull << 32)) aflag(h, 0xF6E8, 0);
    as_(h, 0xF6C0, new_, 4);
    c = ag(h, 0xF6C6, 2); rld = ag(h, 0xF6DA, 2);
    if (rld) {
        while (inc) {
            if (c > inc) { c -= inc; inc = 0; }
            else { inc -= c ? c : 1; c = rld; pulses++; if (pulses > 4096) break; }
        }
        as_(h, 0xF6C6, c, 2);
    }
    if (pulses) {
        u64 g = ag(h, 0xF6CE, 2), ng = g + pulses;
        if ((m[0x6E2] & 7) == 1 && passes(g, ng, ag(h, 0xF6DC, 2), 0x10000)) aflag(h, 0xF6E8, 3);
        as_(h, 0xF6CE, ng & 0xFFFF, 2);
        h->agckm += pulses;
    }
}
/* channel 0 input captures: TI0A-D, TIOR0 two bits each (01 rising, 10 falling, 11 both) */
static void ti0_edge(HW *h, int k, int rising) {
    static const u32 ICR[4] = {0xF434, 0xF438, 0xF43C, 0xF420};
    u32 io = (h->mem[0x42A] >> (2 * k)) & 3;
    if (!((rising && (io & 1)) || (!rising && (io & 2)))) return;
    as_(h, ICR[k], ag(h, 0xF430, 4), 4); aflag(h, 0xF42C, k);
}
/* channel 9 event counters: TI9A-F, ECNT9x counts the TCR9 edges; the edge while ECNT9x = GR9x
   sets CMF9x and clears the counter */
static void ti9_edge(HW *h, int k, int rising) {
    u8 *m = h->mem; u32 eg = (m[0x698 + 2 * (k / 2)] >> (4 * (k & 1))) & 3, e;
    if (!((rising && (eg & 1)) || (!rising && (eg & 2)))) return;
    e = m[0x680 + 2 * k];
    if (e == m[0x68C + 2 * k]) { aflag(h, 0xF69E, k); m[0x680 + 2 * k] = 0; }
    else m[0x680 + 2 * k] = (u8)(e + 1);
}
static void eng_edge(HW *h, int sig, int rising) {
    u32 r = h->eng_route[sig]; int k;
    h->eng_level[sig] = (u32)rising; h->eng_edges[sig]++;
    if (r & IN_TI10) ti10_edge(h, rising);
    for (k = 0; k < 4; k++) if (r & (IN_TI0A << k)) ti0_edge(h, k, rising);
    for (k = 0; k < 6; k++) if (r & (IN_TI9A << k)) ti9_edge(h, k, rising);
}
/* the wheel turns by pclk cycles: crank teeth (eng_teeth, the last eng_missing left out; rising
   at the tooth's start, falling half a tooth later) every 360 degrees, cam edges every 720 */
static void eng_tick(HW *h, u32 pclk) {
    double d = h->eng_rpm * 6.0 * pclk / h->eng_pclk_hz, a0 = h->eng_deg, a1 = a0 + d, half;
    long j0, j1, j; int s, e;
    if (d <= 0 || h->eng_teeth == 0) return;
    half = 180.0 / h->eng_teeth;
    j0 = (long)floor(a0 / half); j1 = (long)floor(a1 / half);
    for (j = j0 + 1; j <= j1; j++) {
        long tooth = (j / 2) % (long)h->eng_teeth;
        if (tooth >= (long)(h->eng_teeth - h->eng_missing)) continue;
        h->eng_deg = j * half; eng_edge(h, 0, (j & 1) == 0);
    }
    for (s = 0; s < (int)h->eng_ncam && s < 3; s++)
        for (e = 0; e < (int)h->eng_ncamedge[s]; e++) {
            double x = h->eng_camedge[s][e];
            if ((a0 < x && x <= a1) || (a0 < x + 720.0 && x + 720.0 <= a1)) { h->eng_deg = x; eng_edge(h, 1 + s, (e & 1) == 0); }
        }
    h->eng_deg = fmod(a1, 720.0);
}

static void atu_tick(HW *h, u32 pclk) {
    u8 *m = h->mem; u32 tstr1 = m[0x401], tstr2 = m[0x400], tstr3 = m[0x402];
    u64 p1 = (m[0x404] & 0x1F) + 1, p2 = (m[0x406] & 0x1F) + 1, p3 = (m[0x408] & 0x1F) + 1;   /* PSCR1-3 at F404 / F406 / F408 (manual table 11.3) */
    Cmp cmp[8]; u32 clr[4]; int i, n, nc;
    h->pclk_now += pclk;
    if (h->eng_on) eng_tick(h, pclk);
    ch10_tick(h, pclk);
    /* channel 0 */
    if (tstr1 & 1) {
        u64 inc = counts(h, K0, pclk, p1);
        if (inc) {
            u64 old = ag(h, 0xF430, 4), new_ = old + inc; int k;
            u32 itv1 = m[0x424], itv2a = m[0x426], itv2b = m[0x428];
            for (k = 6; k < 14; k++) {
                u64 rises = ((new_ >> k) + 1) / 2 - ((old >> k) + 1) / 2;
                if (!rises) continue;
                if (k <= 9) {
                    if (itv1 >> (k - 6) & 1) aflag(h, 0xF42C, 5);
                    if (itv1 >> (k - 2) & 1) ad_trigger(h, 2);
                } else {
                    if (itv2a >> (k - 10) & 1) aflag(h, 0xF42C, 6);
                    if (itv2a >> (k - 6) & 1) ad_trigger(h, 0);
                    if (itv2b >> (k - 10) & 1) aflag(h, 0xF42C, 7);
                    if (itv2b >> (k - 6) & 1) ad_trigger(h, 1);
                }
            }
            if (new_ >> 32) aflag(h, 0xF42C, 4);
            as_(h, 0xF430, new_, 4);
        }
    }
    /* channel 1 */
    if (tstr1 & 2) {
        static const u32 T1[8] = {0xF459, 0xF459, 0xF458, 0xF458, 0xF45B, 0xF45B, 0xF45A, 0xF45A};
        for (n = 0, i = 0; i < 8; i++) if (gr_compare(h, T1[i], i & 1)) { cmp[n].gr = 0xF444 + 2 * i; cmp[n].tsr = 0xF45E; cmp[n].bit = i; n++; }
        up_inc(h, 0xF440, clk_inc(h, K1A, pclk, p1, m[0x45D] & 0xF), cmp, n, 0, 0, 0xF45E, 8, 16);
    }
    if (tstr1 & 8) {
        cmp[0].gr = 0xF454; cmp[0].tsr = 0xF460; cmp[0].bit = 0;
        up_inc(h, 0xF442, clk_inc(h, K1B, pclk, p1, m[0x45C] & 0xF), cmp, 1, 0, 0, 0xF460, 8, 16);
    }
    /* channel 2 */
    if (tstr1 & 4) {
        static const u32 T2[8] = {0xF627, 0xF627, 0xF626, 0xF626, 0xF629, 0xF629, 0xF628, 0xF628};
        for (n = 0, i = 0; i < 8; i++) if (gr_compare(h, T2[i], i & 1)) { cmp[n].gr = 0xF604 + 2 * i; cmp[n].tsr = 0xF62C; cmp[n].bit = i; n++; }
        up_inc(h, 0xF600, clk_inc(h, K2A, pclk, p1, m[0x62B] & 0xF), cmp, n, 0, 0, 0xF62C, 8, 16);
    }
    if (tstr1 & 8) {
        for (i = 0; i < 8; i++) { cmp[i].gr = 0xF614 + 2 * i; cmp[i].tsr = 0xF62E; cmp[i].bit = i; }
        up_inc(h, 0xF602, clk_inc(h, K2B, pclk, p1, m[0x62A] & 0xF), cmp, 8, 0, 0, 0xF62E, 8, 16);
    }
    /* channels 3-5 */
    {
        static const u32 CH[3][6] = {{0x10, 0xF4A0, 0x4AC, 0xF4AB, 0xF4AA, 0}, {0x20, 0xF4C0, 0x4CC, 0xF4CB, 0xF4CA, 5},
                                     {0x40, 0xF4E0, 0x4EC, 0xF4EB, 0xF4EA, 10}};
        int j;
        for (j = 0; j < 3; j++) {
            u32 start = CH[j][0], base = CH[j][1], tcr = CH[j][2], ta = CH[j][3], tb = CH[j][4]; int fb = (int)CH[j][5];
            u32 tiors[4] = {ta, ta, tb, tb}; int nib[4] = {0, 1, 0, 1};
            if (!(tstr1 & start)) continue;
            for (n = 0, nc = 0, i = 0; i < 4; i++) {
                if (gr_compare(h, tiors[i], nib[i])) {
                    cmp[n].gr = base + 2 + 2 * i; cmp[n].tsr = 0xF480; cmp[n].bit = fb + i; n++;
                    if (cci(h, tiors[i], nib[i])) clr[nc++] = base + 2 + 2 * i;
                }
            }
            up_inc(h, base, clk_inc(h, K3 + j, pclk, p1, m[tcr] & 0xF), cmp, n, clr, nc, 0xF480, fb + 4, 16);
        }
    }
    /* channels 6 and 7 */
    {
        static const u32 CH[2][6] = {{0xF500, 0xF522, 0x521, 0x520, 0, 6}, {0xF580, 0xF5A2, 0x5A1, 0x5A0, 4, 7}};
        int j;
        for (j = 0; j < 2; j++) {
            u32 base = CH[j][0], tsr = CH[j][1], tcra = CH[j][2], tcrb = CH[j][3], shift = CH[j][4];
            u64 pk = j == 0 ? p2 : p3;
            for (i = 0; i < 4; i++) {
                u32 cks;
                if (!(tstr2 >> (shift + i) & 1)) continue;
                cks = (m[i < 2 ? tcra : tcrb] >> (4 * (i & 1))) & 7;
                if (!sel(cks)) continue;
                cmp[0].gr = base + 8 + 2 * i; cmp[0].tsr = tsr; cmp[0].bit = i; clr[0] = base + 8 + 2 * i;
                up(h, (j == 0 ? K6 : K7) + i, base + 2 * i, pclk, pk * sel(cks), cmp, 1, clr, 1, 0, 0, 16);
            }
        }
    }
    /* channel 8 */
    {
        u32 dstr = ag(h, 0xF666, 2);
        if (dstr) {
            for (i = 0; i < 16; i++) {
                u32 cks, a, v; u64 dec;
                if (!(dstr >> i & 1)) continue;
                cks = (m[0x668] >> (i >= 8 ? 4 : 0)) & 7;
                if (!sel(cks)) continue;
                dec = counts(h, K8 + i, pclk, p1 * sel(cks));
                if (!dec) continue;
                a = 0xF640 + 2 * i; v = ag(h, a, 2);
                if (dec >= v) { as_(h, a, 0, 2); dstr &= ~(1u << i); aflag(h, 0xF66A, i); }
                else as_(h, a, v - dec, 2);
            }
            m[0x666] = (u8)(dstr >> 8); m[0x667] = (u8)dstr;
        }
    }
    /* channel 11 */
    if ((tstr3 & 1) && sel(m[0x5C8] & 7)) {
        for (n = 0, i = 0; i < 2; i++) if (gr_compare(h, 0xF5C6, i)) { cmp[n].gr = 0xF5C2 + 2 * i; cmp[n].tsr = 0xF5CA; cmp[n].bit = i; n++; }
        up(h, K11, 0xF5C0, pclk, p1 * sel(m[0x5C8] & 7), cmp, n, 0, 0, 0xF5CA, 8, 16);
    }
    h->agck_last = h->agck; h->agckm_last = h->agckm;
}
static const u32 ATU_TSR[12] = {0xF42C, 0xF45E, 0xF460, 0xF62C, 0xF62E, 0xF480, 0xF522, 0xF5A2, 0xF66A, 0xF69E, 0xF6E8, 0xF5CA};
static void atu_wr(HW *h, u32 a, int n, u32 v) {
    int i, j;
    for (i = 0; i < n; i++) {
        u32 x = a + i, o = x & 0xFFF, b = (v >> (8 * (n - 1 - i))) & 0xFF; int isflag = 0;
        if (o >= 0x700) continue;
        for (j = 0; j < 12; j++) if ((x & 0xFFFF) == ATU_TSR[j] || (x & 0xFFFF) == ATU_TSR[j] + 1) isflag = 1;
        if (isflag) h->mem[o] &= (u8)b;
        else if (x == 0xFFFFF666u || x == 0xFFFFF667u) h->mem[o] |= (u8)b;
        else if (x == 0xFFFFF402u) h->mem[o] = (u8)(b & 1);
        else if (x >= 0xFFFFF404u && x <= 0xFFFFF40Bu && !(x & 1)) h->mem[o] = (u8)(b & 0x1F);
        else h->mem[o] = (u8)b;
    }
}
/* (TSR, TIER, bit, vector): the list periph.ATU._irq_sources gives */
typedef struct { u16 tsr, tier; u8 bit, vec; } Irq;
static Irq ATU_IRQ[128]; static int n_atu_irq = 0;
static void atu_irq_build(void) {
    int i;
    #define ON(t, e, b, v) (ATU_IRQ[n_atu_irq].tsr = (t) & 0xFFF, ATU_IRQ[n_atu_irq].tier = (e) & 0xFFF, ATU_IRQ[n_atu_irq].bit = (u8)(b), ATU_IRQ[n_atu_irq++].vec = (u8)(v))
    if (n_atu_irq) return;
    { static const int V[4] = {84, 86, 88, 90}; for (i = 0; i < 4; i++) ON(0xF42C, 0xF42E, i, V[i]); }
    ON(0xF42C, 0xF42E, 4, 92);
    for (i = 0; i < 8; i++) ON(0xF45E, 0xF462, i, 96 + i);
    ON(0xF460, 0xF464, 0, 96);
    ON(0xF45E, 0xF462, 8, 104); ON(0xF460, 0xF464, 8, 104);
    for (i = 0; i < 8; i++) { ON(0xF62C, 0xF630, i, 108 + i); ON(0xF62E, 0xF632, i, 108 + i); }
    ON(0xF62C, 0xF630, 8, 116); ON(0xF62E, 0xF632, 8, 116);
    for (i = 0; i < 4; i++) ON(0xF480, 0xF482, i, 120 + i);
    ON(0xF480, 0xF482, 4, 124);
    for (i = 0; i < 4; i++) ON(0xF480, 0xF482, 5 + i, 128 + i);
    ON(0xF480, 0xF482, 9, 132);
    for (i = 0; i < 4; i++) ON(0xF480, 0xF482, 10 + i, 136 + i);
    ON(0xF480, 0xF482, 14, 140);
    for (i = 0; i < 4; i++) { ON(0xF522, 0xF524, i, 144 + i); ON(0xF5A2, 0xF5A4, i, 148 + i); }
    for (i = 0; i < 16; i++) ON(0xF66A, 0xF66C, i, 152 + i);
    { static const int V[6] = {168, 169, 170, 171, 172, 174}; for (i = 0; i < 6; i++) ON(0xF69E, 0xF6A0, i, V[i]); }
    ON(0xF5CA, 0xF5CC, 0, 184); ON(0xF5CA, 0xF5CC, 1, 186); ON(0xF5CA, 0xF5CC, 8, 187);
    ON(0xF6E8, 0xF6EA, 0, 176); ON(0xF6E8, 0xF6EA, 2, 178); ON(0xF6E8, 0xF6EA, 1, 180); ON(0xF6E8, 0xF6EA, 3, 180);
    #undef ON
    {   /* stable sort by (TSR, TIER) so each pair is one run */
        int a, b;
        for (a = 1; a < n_atu_irq; a++) {
            Irq t = ATU_IRQ[a]; b = a - 1;
            while (b >= 0 && (ATU_IRQ[b].tsr > t.tsr || (ATU_IRQ[b].tsr == t.tsr && ATU_IRQ[b].tier > t.tier))) { ATU_IRQ[b + 1] = ATU_IRQ[b]; b--; }
            ATU_IRQ[b + 1] = t;
        }
    }
}

/* ------------------------------------------------------------------ INTC */
static s8 VEC_REG[256], VEC_FIELD[256];
static void intc_build(void) {
    static const struct { u8 v[4]; u8 nv, reg, field; } MAP[] = {
        {{64}, 1, 0, 3}, {{65}, 1, 0, 2}, {{66}, 1, 0, 1}, {{67}, 1, 0, 0},
        {{68}, 1, 1, 3}, {{69}, 1, 1, 2}, {{70}, 1, 1, 1}, {{71}, 1, 1, 0},
        {{72, 74}, 2, 2, 3}, {{76, 78}, 2, 2, 2}, {{80}, 1, 2, 1}, {{84, 86}, 2, 2, 0},
        {{88, 90}, 2, 3, 3}, {{92}, 1, 3, 2}, {{96, 97, 98, 99}, 4, 3, 1}, {{100, 101, 102, 103}, 4, 3, 0},
        {{104}, 1, 4, 3}, {{108, 109, 110, 111}, 4, 4, 2}, {{112, 113, 114, 115}, 4, 4, 1}, {{116}, 1, 4, 0},
        {{120, 121, 122, 123}, 4, 5, 3}, {{124}, 1, 5, 2}, {{128, 129, 130, 131}, 4, 5, 1}, {{132}, 1, 5, 0},
        {{136, 137, 138, 139}, 4, 6, 3}, {{140}, 1, 6, 2}, {{144, 145, 146, 147}, 4, 6, 1}, {{148, 149, 150, 151}, 4, 6, 0},
        {{152, 153, 154, 155}, 4, 7, 3}, {{156, 157, 158, 159}, 4, 7, 2}, {{160, 161, 162, 163}, 4, 7, 1}, {{164, 165, 166, 167}, 4, 7, 0},
        {{168, 169, 170, 171}, 4, 8, 3}, {{172, 174}, 2, 8, 2}, {{176, 178}, 2, 8, 1}, {{180}, 1, 8, 0},
        {{184, 186, 187}, 3, 9, 3}, {{188, 189, 190}, 3, 9, 2}, {{192, 193, 194}, 3, 9, 1}, {{196}, 1, 9, 0},
        {{200, 201, 202, 203}, 4, 10, 3}, {{204, 205, 206, 207}, 4, 10, 2}, {{208, 209, 210, 211}, 4, 10, 1}, {{212, 213, 214, 215}, 4, 10, 0},
        {{216, 217, 218, 219}, 4, 11, 3}, {{220, 221, 222, 223}, 4, 11, 2}, {{224}, 1, 11, 1}, {{228, 229, 230, 231}, 4, 11, 0},
    };
    size_t i; int j;
    for (i = 0; i < 256; i++) VEC_REG[i] = -1;
    for (i = 0; i < sizeof MAP / sizeof MAP[0]; i++)
        for (j = 0; j < MAP[i].nv; j++) { VEC_REG[MAP[i].v[j]] = (s8)MAP[i].reg; VEC_FIELD[MAP[i].v[j]] = (s8)MAP[i].field; }
}
static inline void cand(HW *h, u32 vec, u32 *blv, u32 *bvec) {
    u32 lv = VEC_REG[vec] < 0 ? 0 : (h->ipr[VEC_REG[vec]] >> (4 * VEC_FIELD[vec])) & 0xF;
    if (lv && (*blv == 0 || lv > *blv || (lv == *blv && vec < *bvec))) { *blv = lv; *bvec = vec; }
}
/* INTC.pending(): best (level, vector); level 0 = none */
static u32 pending(HW *h, u32 *vec) {
    u32 lv = 0, v = 0; int i, u;
    for (i = 0; i < 4; i++) if ((h->chcr[i] & 6) == 6) cand(h, 72 + 2 * i, &lv, &v);
    if ((h->tcsr & 0xC0) == 0x80) cand(h, 224, &lv, &v);
    for (i = 0; i < 2; i++) if ((h->ccsr[i] & 0xC0) == 0xC0) cand(h, i ? 192 : 188, &lv, &v);
    for (i = 0; i < 5; i++) {
        u32 s = h->ssr[i], r = h->scr[i], b = 200 + 4 * i;
        if ((r & 0x40) && (s & 0x38)) cand(h, b, &lv, &v);
        if ((r & 0x40) && (s & 0x40)) cand(h, b + 1, &lv, &v);
        if ((r & 0x80) && (s & 0x80)) cand(h, b + 2, &lv, &v);
        if ((r & 0x04) && (s & 0x04)) cand(h, b + 3, &lv, &v);
    }
    for (u = 0; u < 3; u++) if ((h->acsr[u] & 0xC0) == 0xC0) cand(h, AD_VEC[u], &lv, &v);
    if (h->mem[0x42D] & 0xE0) cand(h, 80, &lv, &v);
    /* ATU_IRQ is in runs of the same (TSR, TIER) pair: one AND per run, bits only when it is set */
    for (i = 0; i < n_atu_irq; ) {
        const Irq *q = &ATU_IRQ[i]; int j = i;
        u32 x = (((u32)h->mem[q->tsr] << 8) | h->mem[q->tsr + 1]) & (((u32)h->mem[q->tier] << 8) | h->mem[q->tier + 1]);
        while (j < n_atu_irq && ATU_IRQ[j].tsr == q->tsr && ATU_IRQ[j].tier == q->tier) {
            if (x >> ATU_IRQ[j].bit & 1) cand(h, ATU_IRQ[j].vec, &lv, &v);
            j++;
        }
        i = j;
    }
    for (i = 0; i < 2; i++) {
        u32 act = can_irr(h, i) & ~h->imr[i], b = i ? 228 : 220;
        if (act & 0x0078) cand(h, b, &lv, &v);
        if (act & 0xFE81) cand(h, b + 1, &lv, &v);
        if (act & 0x0006) cand(h, b + 2, &lv, &v);
        if (act & 0x0100) cand(h, b + 3, &lv, &v);
    }
    *vec = v; return lv;
}

/* ------------------------------------------------------------------ HCAN-II */
static u32 can_gsr(HW *h, int c) {
    u32 m = h->mcr[c];
    return ((m & 1) << 3) | ((m & 0x22) ? 0x10u : 0) | (h->txpr[c] ? 0 : 4u);
}
static u32 can_irr(HW *h, int c) {
    u32 mask = ~h->mbimr[c], v = h->irr[c] & ~0x0306u;
    if (h->rxpr[c] & mask) v |= 2;
    if (h->rfpr[c] & mask) v |= 4;
    if ((h->txack[c] | h->aback[c]) & mask) v |= 0x100;
    if (h->umsr[c]) v |= 0x200;
    return v;
}
static u32 *can_pair(HW *h, int c, u32 base) {
    switch (base) {
    case 0x20: return &h->txpr[c]; case 0x30: return &h->txack[c]; case 0x38: return &h->aback[c];
    case 0x40: return &h->rxpr[c]; case 0x48: return &h->rfpr[c]; case 0x50: return &h->mbimr[c];
    case 0x58: return &h->umsr[c];
    }
    return 0;
}
static u32 can_reg16(HW *h, int c, u32 o) {
    u32 base;
    if (o == 0x00) return h->mcr[c];
    if (o == 0x02) return can_gsr(h, c);
    if (o == 0x08) return can_irr(h, c);
    if (o == 0x0A) return h->imr[c];
    if (o == 0x0C) return 0;
    for (base = 0x20; base <= 0x58; base += 8) {
        if (o == base || o == base + 2) {
            u32 *p = can_pair(h, c, base), v = p ? *p : 0;
            return o == base ? (v >> 16) & 0xFFFF : v & 0xFFFF;
        }
    }
    return ((u32)h->cmem[c][o] << 8) | h->cmem[c][o + 1];
}
static void can_put16(HW *h, int c, u32 o, u32 v) {
    u32 base;
    if (o == 0x00) {
        u32 old = h->mcr[c]; h->mcr[c] = v;
        if ((v & 1) && !(old & 1)) h->irr[c] |= 1;
        if ((v & 0x22) && !(old & 0x22) && !(v & 1)) h->irr[c] |= 1;
        return;
    }
    if (o == 0x02 || o == 0x0C) return;
    if (o == 0x08) { h->irr[c] &= ~(v & 0xFCF9u); return; }
    if (o == 0x0A) { h->imr[c] = v; return; }
    for (base = 0x20; base <= 0x58; base += 8) {
        if (o == base || o == base + 2) {
            u32 bits = o == base ? (v << 16) : v;
            if (base == 0x20) h->txpr[c] |= bits & ~1u;
            else if (base == 0x28) {
                u32 cancel = h->txpr[c] & bits & ~1u;
                if (h->inflight[c] >= 0 && h->inflight[c] < 32) cancel &= ~(1u << h->inflight[c]);
                h->txpr[c] &= ~cancel; h->aback[c] |= cancel;
            } else if (base == 0x50) {
                u32 keep = o == base ? 0xFFFFu : 0xFFFF0000u;
                h->mbimr[c] = (h->mbimr[c] & keep) | bits;
            } else *can_pair(h, c, base) &= ~bits;
            return;
        }
    }
    h->cmem[c][o] = (u8)(v >> 8); h->cmem[c][o + 1] = (u8)v;
}
static u32 can_rd(HW *h, u32 a, int n) {
    u32 out = 0; int i;
    for (i = 0; i < n; i++) {
        u32 x = a + i, c = (x - 0xFFFFD000u) >> 11, o = (x - 0xFFFFD000u) & 0x7FF, w;
        if (c > 1) { out <<= 8; continue; }
        w = can_reg16(h, (int)c, o & ~1u);
        out = (out << 8) | ((o & 1) ? (w & 0xFF) : (w >> 8));
    }
    return out;
}
static void can_wr(HW *h, u32 a, int n, u32 v) {
    int i = 0;
    while (i < n) {
        u32 x = a + i, c = (x - 0xFFFFD000u) >> 11, o = (x - 0xFFFFD000u) & 0x7FF, b, w, oo;
        if (c > 1) { i++; continue; }
        if (!(o & 1) && i + 1 < n) { can_put16(h, (int)c, o, (v >> (8 * (n - i - 2))) & 0xFFFF); i += 2; continue; }
        b = (v >> (8 * (n - i - 1))) & 0xFF;
        if (o >= 0x100) h->cmem[c][o] = (u8)b;
        else {
            oo = o & ~1u; w = can_reg16(h, (int)c, oo);
            w = !(o & 1) ? ((w & 0x00FF) | (b << 8)) : ((w & 0xFF00) | b);
            if (oo == 0x08 || oo == 0x30 || oo == 0x38 || oo == 0x40 || oo == 0x48 || oo == 0x58) w = !(o & 1) ? (b << 8) : b;
            can_put16(h, (int)c, oo, w);
        }
        i++;
    }
}
static inline u32 mbw(HW *h, int c, u32 o) { return ((u32)h->cmem[c][o] << 8) | h->cmem[c][o + 1]; }
static void can_frame_of(HW *h, int c, int n, CanFrame *f) {
    u32 o = 0x100 + 32 * (u32)n, w0 = mbw(h, c, o), w1 = mbw(h, c, o + 2), std = (w0 >> 4) & 0x7FF, dlc, i;
    f->ext = (w0 >> 2) & 1;
    f->id = f->ext ? ((std << 18) | ((w0 & 3) << 16) | w1) : std;
    dlc = h->cmem[c][o + 5] & 0xF; f->len = dlc < 8 ? dlc : 8; f->pad = 0;
    memset(f->data, 0, 8);
    for (i = 0; i < f->len; i++) f->data[i] = h->cmem[c][o + 8 + i];
}
static u64 can_arb(HW *h, int c, int n) {
    CanFrame f; can_frame_of(h, c, n, &f);
    return f.ext ? (((u64)(f.id >> 18) << 19) | (1ull << 18) | (f.id & 0x3FFFF)) : ((u64)f.id << 19);
}
static int can_accept(HW *h, int c, const CanFrame *f) {
    u32 w0, w1; int n;
    if (f->ext) { w0 = (((f->id >> 18) & 0x7FF) << 4) | 4 | ((f->id >> 16) & 3); w1 = f->id & 0xFFFF; }
    else { w0 = (f->id & 0x7FF) << 4; w1 = 0; }
    for (n = 31; n >= 0; n--) {
        u32 o = 0x100 + 32 * (u32)n, mbc = h->cmem[c][o + 4] & 7, m0, m1, l0, l1, cmp0, cmp1, bit, i;
        if (mbc != 2 && mbc != 4 && mbc != 5) continue;
        m0 = mbw(h, c, o); m1 = mbw(h, c, o + 2); l0 = mbw(h, c, o + 0x10); l1 = mbw(h, c, o + 0x12);
        if (((m0 >> 2) & 1) != f->ext) continue;
        cmp0 = 0x7FF0u | (f->ext ? 3u : 0); cmp1 = f->ext ? 0xFFFFu : 0;
        if (((m0 ^ w0) & cmp0 & ~l0) || ((m1 ^ w1) & cmp1 & ~l1)) continue;
        bit = 1u << n;
        if (h->rxpr[c] & bit) {
            h->umsr[c] |= bit;
            if (h->cmem[c][o + 4] & 0x20) return 1;
        }
        h->cmem[c][o] = (u8)(w0 >> 8); h->cmem[c][o + 1] = (u8)w0;
        h->cmem[c][o + 2] = (u8)(w1 >> 8); h->cmem[c][o + 3] = (u8)w1;
        h->cmem[c][o + 5] = (u8)((h->cmem[c][o + 5] & 0xF0) | f->len);
        for (i = 0; i < 8; i++) h->cmem[c][o + 8 + i] = i < f->len ? f->data[i] : 0;
        h->rxpr[c] |= bit;
        return 1;
    }
    return 0;
}
static void can_tick(HW *h, u32 pclk) {
    int c;
    for (c = 0; c < 2; c++) {
        if (h->mcr[c] & 0x23) continue;
        if (h->cbusy[c] > 0) {
            s32 f;
            h->cbusy[c] -= pclk;
            if (h->cbusy[c] > 0) continue;
            f = h->inflight[c]; h->inflight[c] = -1;
            if (f == CAN_RXF) { if (!can_accept(h, c, &h->cin[c])) h->cdropped[c]++; }
            else if (f >= 0) {
                u32 bit = 1u << f, t = (h->ctx_tail[c] + 1) % CAN_TXQ;
                if (t != h->ctx_head[c]) { can_frame_of(h, c, f, &h->ctx[c][h->ctx_tail[c]]); h->ctx_tail[c] = t; }
                else h->ctx_lost[c]++;
                h->txpr[c] &= ~bit; h->txack[c] |= bit;
            }
        }
        if (h->inflight[c] == -1) {
            if (h->crx_head[c] != h->crx_tail[c]) {
                h->cin[c] = h->crx[c][h->crx_head[c]]; h->crx_head[c] = (h->crx_head[c] + 1) % CAN_RXQ;
                h->inflight[c] = CAN_RXF; h->cbusy[c] = CAN_FRAME_PCLK;
            } else if (h->txpr[c]) {
                int n, best = -1; u64 ba = 0;
                if (h->mcr[c] & 4) { for (n = 31; n >= 0; n--) if (h->txpr[c] >> n & 1) { best = n; break; } }
                else for (n = 31; n >= 0; n--) {           /* lowest arbitration value; ties: higher mailbox */
                    u64 av;
                    if (!(h->txpr[c] >> n & 1)) continue;
                    av = can_arb(h, c, n);
                    if (best < 0 || av < ba) { best = n; ba = av; }
                }
                h->inflight[c] = best; h->cbusy[c] = CAN_FRAME_PCLK;
            }
        }
    }
}

/* ------------------------------------------------------------------ bus entry points */
static int stub_rd(HW *h, u32 a, int n, u32 *v) {
    u32 out = 0; int i;
    if (!h->stubs_on || a < STUB0) return 0;
    for (i = 0; i < n; i++) out = (out << 8) | h->stub[a + i - STUB0];
    *v = out; h->io_r[a - STUB0]++; return 1;
}
static int stub_wr(HW *h, u32 a, int n, u32 v) {
    int i;
    if (!h->stubs_on || a < STUB0) return 0;
    for (i = 0; i < n; i++) h->stub[a + i - STUB0] = (u8)(v >> (8 * (n - 1 - i)));
    h->io_w[a - STUB0]++; return 1;
}
static int hw_rd(CPU *c, u32 a, int n, u32 *v) {
    int m = model_of(a); HW *h = c->hw; u32 st, sz;
    if ((u64)a + n > 0x100000000ull) return 0;
    switch (m) {
    case M_NONE: return stub_rd(h, a, n, v);
    case M_WDT: *v = wdt_rd(h, a, n); break;
    case M_CAN: *v = can_rd(h, a, n); break;
    case M_ATU: { u32 o = a & 0xFFF; int i; u32 out = 0; for (i = 0; i < n && o + i < 0x700; i++) out = (out << 8) | h->mem[o + i]; *v = out; break; }  /* a short slice, as periph.py */
    default:
        if (find(m, a, &st, &sz) < 0) return stub_rd(h, a, n, v);
        *v = regs_rd(c, m, a, n);
    }
    h->io_r[a - STUB0]++;
    return 1;
}
static int hw_wr(CPU *c, u32 a, int n, u32 v) {
    int m = model_of(a); HW *h = c->hw; u32 st, sz;
    if ((u64)a + n > 0x100000000ull) return 0;
    switch (m) {
    case M_NONE: return stub_wr(h, a, n, v);
    case M_WDT: h->io_w[a - STUB0]++; wdt_wr(h, a, n, v); return 1;
    case M_ATU: h->io_w[a - STUB0]++; atu_wr(h, a, n, v); return 1;
    case M_CAN: h->io_w[a - STUB0]++; can_wr(h, a, n, v); return 1;
    default:
        if (find(m, a, &st, &sz) < 0) return stub_wr(h, a, n, v);
        h->io_w[a - STUB0]++;
        regs_wr(c, m, a, n, v);
    }
    return 1;
}
static void hw_tick(CPU *c, u32 pclk) {
    HW *h = c->hw;
    wdt_tick(c, pclk); cmt_tick(h, pclk); sci_tick(c, pclk); ad_tick(c, pclk); atu_tick(h, pclk); can_tick(h, pclk);
}
static void hw_init(HW *h) {
    int i;
    memset(h, 0, sizeof *h);
    h->tcsr = 0x18; h->rstcsr = 0x1F;
    h->ccor[0] = h->ccor[1] = 0xFFFF;
    for (i = 0; i < 5; i++) { h->brr[i] = 0xFF; h->tdr[i] = 0xFF; h->ssr[i] = 0x84; h->sdcr[i] = 0xF2; }
    for (i = 0; i < 3; i++) h->acr[i] = 0x0F;
    for (i = 0; i < 2; i++) { h->mcr[i] = 1; h->irr[i] = 1; h->imr[i] = 0xFFFF; h->mbimr[i] = 0xFFFFFFFFu; h->inflight[i] = -1; }
    atu_irq_build(); intc_build();
}

/* ------------------------------------------------------------------ exports */
EXPORT u32 sh_hw_sizeof(void) { return (u32)sizeof(HW); }
EXPORT HW *sh_hw(CPU *c) { return c->hw; }
EXPORT void sh_hw_enable(CPU *c, u8 *cs1, ev_fn ev) {
    if (!c->hw) c->hw = (HW *)malloc(sizeof(HW));
    hw_init(c->hw); c->cs1 = cs1; c->ev = ev; c->hw_on = 1;
}
/* a model's byte as a read would give it, without counting (lockstep) */
EXPORT int sh_hw_peek(CPU *c, u32 a, u32 *v) {
    u64 r = c->hw->io_r[a >= STUB0 ? a - STUB0 : 0]; int ok;
    if (model_of(a) == M_PORT) return 0;                /* reading a data register counts board inputs */
    ok = hw_rd(c, a, 1, v);
    if (a >= STUB0) c->hw->io_r[a - STUB0] = r;
    return ok;
}
/* the virtual CAN bus: a frame to the ECU (0 = queue full), a frame from the ECU (0 = none) */
EXPORT int sh_can_push(CPU *c, u32 ch, u32 id, u32 ext, u32 len, const u8 *data) {
    HW *h = c->hw; u32 t = (h->crx_tail[ch] + 1) % CAN_RXQ, i; CanFrame *f;
    if (ch > 1 || t == h->crx_head[ch]) return 0;
    f = &h->crx[ch][h->crx_tail[ch]]; f->id = id; f->ext = ext & 1; f->len = len > 8 ? 8 : len; f->pad = 0;
    for (i = 0; i < 8; i++) f->data[i] = i < f->len ? data[i] : 0;
    h->crx_tail[ch] = t; return 1;
}
EXPORT int sh_can_pop(CPU *c, u32 ch, CanFrame *out) {
    HW *h = c->hw;
    if (ch > 1 || h->ctx_head[ch] == h->ctx_tail[ch]) return 0;
    *out = h->ctx[ch][h->ctx_head[ch]]; h->ctx_head[ch] = (h->ctx_head[ch] + 1) % CAN_TXQ; return 1;
}
EXPORT void sh_hw_rx_push(CPU *c, u32 ch, u32 byte) {
    HW *h = c->hw; u32 t = (h->rx_tail[ch] + 1) & 63;
    if (t != h->rx_head[ch]) { h->rxq[ch][h->rx_tail[ch]] = byte & 0xFF; h->rx_tail[ch] = t; }
}
/* run `chunks` times: `tick` instructions, then the peripherals by `pclk` cycles, then the
   interrupt the INTC asks for (sh7058.run does the same in Python) */
EXPORT void sh_run_sys(CPU *c, u64 chunks, u32 tick, u32 pclk) {
    HW *h = c->hw;
    while (chunks--) {
        u32 k, lv, vec;
        for (k = 0; k < tick; k++) step(c);
        h->now = S->icount;
        hw_tick(c, pclk);
        lv = pending(h, &vec);
        if (lv && !S->in_slot && lv > ((S->sr >> 4) & 0xF)) { exception(c, vec, S->pc, (int)lv); h->taken[vec]++; }
    }
}
