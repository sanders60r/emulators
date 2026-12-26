#include <math.h>
/*
 * C167 core for Bosch ME7 emulation - C port of c167.py / c167_exec.py /
 * the timer, interrupt, PEC and ADC parts of periph.py.
 * SSC, ports, EEPROM and the monitoring ASIC stay in Python and are reached
 * through per-word read/write hooks on 0xF000..0xFFFF.
 *
 * Build: gcc -O2 -shared -fPIC -o c167core.so c167core.c
 */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

#define DPP0 0xFE00
#define CSPR 0xFE08
#define MDH 0xFE0C
#define MDL 0xFE0E
#define CPR 0xFE10
#define SPR 0xFE12
#define STKOV 0xFE14
#define STKUN 0xFE16
#define PSWR 0xFF10
#define SYSCON 0xFF12
#define ZEROS 0xFF1C
#define ONES 0xFF1E

#define F_N 1
#define F_C 2
#define F_V 4
#define F_Z 8
#define F_E 16
#define F_MULIP 32
#define F_IEN 0x800
#define FLAGS (F_N|F_C|F_V|F_Z|F_E)

#define STATES_PER_INSN 6   /* default; per-CPU value is c->spi (cpu_set_spi / ME7_SPI) */
#define CHUNK 8

typedef uint16_t (*rd_cb_t)(uint32_t a);
typedef void (*wr_cb_t)(uint32_t a, uint32_t v, int mask);

typedef struct {
    uint8_t *flash;
    uint32_t flash_size;
    uint8_t iram[0x10000];
    uint8_t ext[0x20000];
    uint32_t ip;
    int ext_count, ext_kind, ext_esfr, ext_loaded;
    uint32_t ext_val;
    uint64_t icount, states;
    uint64_t wdt_last, wdt_maxgap, wdt_count;   /* SRVWDT bookkeeping (Antler fast-read tests) */
    uint8_t hook_r[0x800], hook_w[0x800];
    rd_cb_t rd_cb;
    wr_cb_t wr_cb;
    int ignore_srst;
    int status;               /* 0 ok, 1 srst, 2 undefined op, 3 break, 4 pwrdn */
    uint32_t status_pc;
    uint32_t srst_count;
    uint32_t srst_pc[64];
    uint16_t srst_r4[64];
    uint16_t srst_r12[64];
    uint32_t srst_ret[64];
    uint64_t srst_ic[64];
    uint32_t flash_writes;
    /* AMD 29F800 command machine (port of Flash Suite's flash29f.py): flash at 0, word mode */
    int fl_on, fl_step, fl_mode;                 /* mode 0 read, 1 program next write, 2 autoselect */
    uint16_t fl_dev;                             /* 0x2258 = 29F800BB, 0x22D6 = BT */
    uint32_t fl_prog, fl_prog_bad, fl_erase, fl_erase_addr[64], fl_erase_len[64];
    uint32_t unmapped;
    int einit;
    /* periph */
    uint64_t frac[16];
    uint32_t pwmm_pos[4];        /* on-chip PWM module: position in each channel's period */
    int adc_busy, adc_scan_ch, adc_wait, adwr_off;
    uint32_t adclog[256][3]; uint32_t adclog_n;   /* icount, kind<<8|ch, pc */
    uint16_t adc_in[16];
    uint32_t int_stats[128];
    uint32_t bp;              /* breakpoint phys, 0xFFFFFFFF = none */
    int spi;                  /* CPU states per instruction (timer ticks per insn) */
    uint32_t last_pc[64];
    int last_i;
    /* native port pin inputs (P2,P3,P4,P6,P7,P8) */
    int native_ports;
    uint16_t pin_in[6];
    /* crank / cam wheel generator */
    int crank_on;
    double crank_period;      /* states per tooth slot */
    double crank_acc;
    int crank_slot, crank_teeth, crank_missing, crank_low;
    uint32_t crank_cc_mask;   /* CAPCOM channels wired to the crank pin */
    int crank_port, crank_bits; /* port index (0=P2) and pin bitmask */
    uint64_t crank_edges;
    /* misfire: per firing segment (2 revs / ncyl) a probability; a misfiring segment's tooth
       periods are stretched by 1 + amp*sin(pi*x) over the segment (the crank slows while that
       cylinder should be firing). Segment 0 starts offset slots after slot 0 (the gap). */
    int mf_ncyl, mf_off, mf_on_seg;
    double mf_prob[8], mf_amp, crank_mult;
    uint32_t mf_count[8], mf_rng;
    int cam_on, cam_slot_on, cam_slot_off;   /* cam level per crank slot over 2 revs */
    uint32_t cam_cc_mask; int cam_port, cam_bits, cam_level;
    /* angle-based cams (0 = intake, 1 = exhaust): up to 8 high windows over 720 crank deg,
       shifted by cam2_shift degrees (VVT advance: edges come earlier) */
    int cam2_on[2], cam2_n[2], cam2_level[2], cam2_port[2], cam2_bits[2];
    double cam2_a[2][8], cam2_b[2][8], cam2_shift[2];
    uint32_t cam2_mask[2];
    /* PWM inputs on capture pins (e.g. the PWM pedal track on P8.3 / CC19) */
    int pwm_on[4];
    double pwm_period[4], pwm_duty[4], pwm_acc[4];
    int pwm_level[4], pwm_port[4], pwm_bits[4];
    uint32_t pwm_cc_mask[4];
    /* PWM sequence: up to 8 (period, duty) pairs cycled one per period (pulse trains such as
       the oil level/temperature sensor frame); pwm_seq_n 0 = plain PWM */
    int pwm_seq_n[4], pwm_seq_i[4];
    double pwm_seq_p[4][8], pwm_seq_d[4][8];
    /* forced RAM bits: applied after every chunk (test-bench overrides) */
    int nforce;
    uint32_t force_addr[32];
    uint16_t force_and[32], force_or[32];
    /* optional per-pc execution counter (profile) */
    uint32_t *prof;
    /* strict C167 behaviour (Flash Suite additions, off by default = original behaviour):
       bit 0 stack overflow/underflow traps (STKOF/STKUF, UM 5.9), bit 1 class B traps (UNDOPC, PRTFLT, ILLINA)
       instead of stopping, bit 2 IDLE waits for an interrupt request, bit 3 PEC COUNT 01h->00h leaves IR set
       (UM table 5-5) and INC 11b acts as 10b */
    int strict, idle, pend_trap, in_trap;
} Cpu;

static Cpu *g;
/* memory map (Flash Suite addition): Volvo ME7.0.1 default = flash at 0, external RAM 0x300000-0x31FFFF;
   Audi ME7.5 (360101) = flash at 0x800000 (low 64 KB also seen at 0), external RAM 0x380000-0x387FFF */
static uint32_t g_fb = 0, g_eb = 0x300000, g_es = 0x20000;
/* optional byte-wide device window on a chip select (ME7.5: CC650 on CS2 at 0x480000, 4 KB): plain bytes, preset from Python */
static uint32_t g_db = 0xFFFFFFFF, g_ds = 0; static uint8_t g_dev[0x1000];
/* C167CS on-chip XRAM 6 KB at 00'C000-00'D7FF (UM 3.3; the 2 KB block E000-E7FF is in iram already).
   Off by default (Volvo map); ME7.5 360101's flash loader runs code there. Stored in iram[] at the same address. */
static uint32_t g_xlo = 0, g_xhi = 0;
/* OPEN QUESTION (ME7.5 360101 flash loader): boot-block code at segment 0 (0x50D0-0x52EC) runs while the flash chip is in
   autoselect (ID) mode. A real chip would then return ID codes, not code, so either segment 0 is not the flash chip during
   programming or this path does not run on the car. g_seg0_plain = 1 keeps segment-0 reads as array data (what the Python
   model does) until that is settled. Off by default. */
static int g_seg0_plain = 0;
/* C167 internal ROM (ME7.5 360101: SYSCON.ROMEN = 1 on the car, the CPU runs 0x0000-0x7FFF from it, not from the
   flash's boot sector; read from a car with Antler's Read CPU ROM, 30 Nov 2026). Loaded with cpu_set_irom; while
   loaded, reset sets ROMEN (as the EA pin does on the car) and segment-0 reads below 0x8000 come from it when
   ROMEN = 1 and ROMS1 = 0. */
static uint8_t g_irom[0x8000]; static int g_irom_on = 0;
#define IROM(c, a) (g_irom_on && (a) < 0x8000 && (r16i((c), 0xFF12) & 0x1400) == 0x0400)
#define XR6(c, a) ((a) >= g_xlo && (a) < g_xhi && ((c)->iram[0xF025] & 0x08) && ((c)->iram[0xFF12] & 0x04))   /* XPERCON.XPER11 and SYSCON.XPEN (UM 9.?) */

/* ------------------------------------------------------------ memory */
static inline uint16_t r16i(Cpu *c, uint32_t a) { return c->iram[a] | (c->iram[a + 1] << 8); }
static inline void w16i(Cpu *c, uint32_t a, uint16_t v) { c->iram[a] = v & 0xFF; c->iram[a + 1] = v >> 8; }

static const uint16_t PORT_A[6] = {0xFFC0, 0xFFC4, 0xFFC8, 0xFFCC, 0xFFD0, 0xFFD4};
static inline int port_idx(uint32_t a) {
    if (a >= 0xFFC0 && a <= 0xFFD4 && !(a & 3)) return (a - 0xFFC0) >> 2;
    return -1;
}
static inline uint16_t port_read(Cpu *c, int i) {
    uint32_t a = PORT_A[i];
    uint16_t latch = c->iram[a] | (c->iram[a + 1] << 8);
    uint16_t dir = c->iram[a + 2] | (c->iram[a + 3] << 8);
    return (latch & dir) | (c->pin_in[i] & ~dir);
}

/* read watch (cwtrace.py): logs (address, pc, width) of every read in [g_wlo, g_whi); off when lo == hi */
static uint32_t g_wlo=0, g_whi=0, g_wn=0; static uint32_t g_wlog[65536][3];
static inline void wlog(Cpu *c, uint32_t a, int w){ if(a>=g_wlo && a<g_whi && g_wn<65536){ g_wlog[g_wn][0]=a; g_wlog[g_wn][1]=c->last_pc[(c->last_i-1)&63]; g_wlog[g_wn][2]=w; g_wn++; } }
/* flash read map (mapcensus.py): per flash byte, a saturating read count, the pc of the last
 * read and the two return addresses on the system stack at that moment (CALLS pushes CSP, IP).
 * Off until cpu_rmap(c, 1). */
#define RMAP_N 0x100000
static int g_ron = 0; static uint8_t g_rcnt[RMAP_N]; static uint32_t g_rpc[RMAP_N][3];
static uint32_t g_rign[8][2]; static int g_nign = 0;      /* reader pc ranges to leave out (checksums) */
static void rmap(Cpu *c, uint32_t a, int w) {
    uint32_t pc = c->last_pc[(c->last_i - 1) & 63];
    for (int i = 0; i < g_nign; i++) if (pc >= g_rign[i][0] && pc < g_rign[i][1]) return;
    for (int k = 0; k < w; k++, a++) {
        if (a >= RMAP_N || (a >= 0xE000 && a < 0x10000)) return;
        if (g_rcnt[a] < 255) g_rcnt[a]++;
        uint16_t sp = c->iram[0xFE12] | (c->iram[0xFE13] << 8);
        g_rpc[a][0] = pc;
        g_rpc[a][1] = ((uint32_t)(c->iram[(uint16_t)(sp + 2)] | (c->iram[(uint16_t)(sp + 3)] << 8)) << 16)
                    | (c->iram[sp] | (c->iram[(uint16_t)(sp + 1)] << 8));
        g_rpc[a][2] = ((uint32_t)(c->iram[(uint16_t)(sp + 6)] | (c->iram[(uint16_t)(sp + 7)] << 8)) << 16)
                    | (c->iram[(uint16_t)(sp + 4)] | (c->iram[(uint16_t)(sp + 5)] << 8));
    }
}
/* RAM write map (logcheck): per RAM byte a saturating write count and the pc of the last
 * write. Index: internal 0x0000-0xFFFF as is, external RAM (g_eb..) at 0x10000 + offset.
 * Off until cpu_wmap(c, 1); cpu_wmap(c, 2) clears and starts. */
#define WMAP_N 0x30000
static int g_won = 0; static uint8_t g_wcnt[WMAP_N]; static uint32_t g_wpc[WMAP_N];
static void wmap(Cpu *c, uint32_t a, int w) {
    uint32_t i;
    if (a >= 0xE000 && a < 0x10000) i = a;
    else if (a >= g_eb && a < g_eb + g_es) i = 0x10000 + (a - g_eb);
    else return;
    uint32_t pc = c->last_pc[(c->last_i - 1) & 63];
    for (int k = 0; k < w && i < WMAP_N; k++, i++) { if (g_wcnt[i] < 255) g_wcnt[i]++; g_wpc[i] = pc; }
}
static inline int fl_id(Cpu *c, uint32_t a, uint16_t *v);
static uint8_t pr8(Cpu *c, uint32_t a) {
    wlog(c,a,1);
    if (g_ron) rmap(c, a, 1);
    if (a < 0x10000) {
        if (c->native_ports && a >= 0xFFC0 && a <= 0xFFD5) {
            int i = port_idx(a & ~1u);
            if (i >= 0) { uint16_t v = port_read(c, i); return (a & 1) ? v >> 8 : v & 0xFF; }
        }
        if (a >= 0xE000) {
            if (a >= 0xF000 && c->hook_r[(a - 0xF000) >> 1]) {
                uint16_t v = c->rd_cb(a & ~1u);
                return (a & 1) ? (v >> 8) : (v & 0xFF);
            }
            return c->iram[a];
        }
        if (XR6(c, a)) return c->iram[a];
        if (IROM(c, a)) return g_irom[a];
        { uint16_t idv; if (!g_seg0_plain && fl_id(c, a, &idv)) return (a & 1) ? idv >> 8 : idv & 0xFF; }
        return c->flash[a];
    }
    if (a >= g_fb && a - g_fb < c->flash_size) { uint32_t o = a - g_fb; uint16_t idv; if (fl_id(c, o, &idv)) return (o & 1) ? idv >> 8 : idv & 0xFF; return c->flash[o]; }
    if (a >= g_eb && a < g_eb + g_es) return c->ext[a - g_eb];
    if (a - g_db < g_ds) return g_dev[a - g_db];
    c->unmapped++;
    return 0xFF;
}

static void adclog(Cpu *c, int kind, int ch);
static uint16_t pr16(Cpu *c, uint32_t a) {
    a &= ~1u;
    wlog(c,a,2);
    if (g_ron) rmap(c, a, 2);
    if (a == 0xFEA0) { adclog(c, c->adc_wait ? 3 : 2, 0); if (c->adc_wait) { c->adc_wait = 0; c->adc_busy = 60; } }
    if (a < 0x10000) {
        if (c->native_ports && a >= 0xFFC0 && a <= 0xFFD4) {
            int i = port_idx(a);
            if (i >= 0) return port_read(c, i);
        }
        if (a >= 0xE000) {
            if (a >= 0xF000 && c->hook_r[(a - 0xF000) >> 1]) return c->rd_cb(a);
            return c->iram[a] | (c->iram[a + 1] << 8);
        }
        if (XR6(c, a)) return c->iram[a] | (c->iram[a + 1] << 8);
        if (IROM(c, a)) return g_irom[a] | (g_irom[a + 1] << 8);
        { uint16_t idv; if (!g_seg0_plain && fl_id(c, a, &idv)) return idv; }
        return c->flash[a] | (c->flash[a + 1] << 8);
    }
    if (a >= g_fb && a - g_fb < c->flash_size) { uint32_t o = a - g_fb; uint16_t idv; if (fl_id(c, o, &idv)) return idv; return c->flash[o] | (c->flash[o + 1] << 8); }
    if (a >= g_eb && a < g_eb + g_es) { uint32_t o = a - g_eb; return c->ext[o] | (c->ext[o + 1] << 8); }
    if (a - g_db < g_ds) { uint32_t o = a - g_db; return g_dev[o] | (g_dev[(o + 1) % 0x1000] << 8); }
    c->unmapped++;
    return 0xFFFF;
}

static void adcon_write(Cpu *c, uint32_t a, uint16_t v, int mask);

/* On-chip CAN message control registers (MCR, 2 bytes at EF10 + 16*n for CAN1 and EE10 + 16*n
 * for CAN2 on the C167CS): each 2-bit field is
 * written as 10 = set, 01 = reset, 11 = leave unchanged. Plain RAM kept the 11s, so the
 * firmware's "11 = don't touch" writes read back as garbage. */
static int is_can_mcr(uint32_t a) { return a >= 0xEE10 && a < 0xF000 && a != 0xEF00 && a != 0xEF01 && (a & 0xE) == 0; }
static uint8_t can_mcr_byte(uint8_t old, uint8_t v) {
    uint8_t r = 0;
    for (int f = 0; f < 8; f += 2) {
        uint8_t nf = (v >> f) & 3;
        r |= (uint8_t)(((nf == 3) ? ((old >> f) & 3) : nf) << f);
    }
    return r;
}


/* ---- AMD 29F800B command machine. Unlock AA@0xAAA 55@0x554, then A0 program (bits 1->0 only),
   80 AA 55 30 sector erase (to FF), 80 AA 55 10 chip erase, 90 autoselect (0: 0x0001, 2: device),
   F0 reset. Operations complete at once, so DQ7 / DQ6 polling reads the final data. */
static const uint32_t FL_BB[] = {0x4000, 0x2000, 0x2000, 0x8000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000,
    0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0x10000, 0};
static void fl_sector(Cpu *c, uint32_t a, uint32_t *lo, uint32_t *len) {
    uint32_t base = 0;
    for (int i = 0; FL_BB[i]; i++) { if (a < base + FL_BB[i]) { *lo = base; *len = FL_BB[i]; return; } base += FL_BB[i]; }
    *lo = a & ~0xFFFFu; *len = 0x10000;
}
static uint32_t g_flog[64][3], g_fln = 0;
static void fl_write(Cpu *c, uint32_t a, uint16_t v, int word) {
    c->flash_writes++;
    g_flog[g_fln & 63][0] = a; g_flog[g_fln & 63][1] = v; g_flog[g_fln & 63][2] = c->fl_mode | c->fl_step << 4; g_fln++;
    if (!c->fl_on || a >= c->flash_size) return;
    if (c->fl_mode == 1) {                       /* program */
        if (word) {
            uint16_t old = c->flash[a & ~1u] | (c->flash[(a & ~1u) + 1] << 8), nw = old & v;
            if (nw != v) c->fl_prog_bad++;
            c->flash[a & ~1u] = nw & 0xFF; c->flash[(a & ~1u) + 1] = nw >> 8;
        } else {
            uint8_t nw = c->flash[a] & (uint8_t)v; if (nw != (uint8_t)v) c->fl_prog_bad++; c->flash[a] = nw;
        }
        c->fl_prog++; c->fl_mode = 0; c->fl_step = 0; return;
    }
    uint8_t d = v & 0xFF; uint32_t o = a & 0xFFF;
    if (d == 0xF0) { c->fl_mode = 0; c->fl_step = 0; return; }
    switch (c->fl_step) {
    case 0: c->fl_step = (o == 0xAAA && d == 0xAA) ? 1 : 0; return;
    case 1: c->fl_step = (o == 0x554 && d == 0x55) ? 2 : 0; return;
    case 2:
        if (o == 0xAAA && d == 0xA0) { c->fl_mode = 1; c->fl_step = 0; return; }
        if (o == 0xAAA && d == 0x90) { c->fl_mode = 2; c->fl_step = 0; return; }
        if (o == 0xAAA && d == 0x80) { c->fl_step = 3; return; }
        c->fl_step = 0; return;
    case 3: c->fl_step = (o == 0xAAA && d == 0xAA) ? 4 : 0; return;
    case 4: c->fl_step = (o == 0x554 && d == 0x55) ? 5 : 0; return;
    case 5: {
        uint32_t lo = 0, len = 0;
        if (d == 0x30) fl_sector(c, a, &lo, &len);
        else if (d == 0x10) { lo = 0; len = c->flash_size; }
        if (len) {
            memset(c->flash + lo, 0xFF, len);
            if (c->fl_erase < 64) { c->fl_erase_addr[c->fl_erase] = lo; c->fl_erase_len[c->fl_erase] = len; }
            c->fl_erase++;
        }
        c->fl_step = (d == 0x30) ? 6 : 0; return; }
    case 6:                                      /* more sector addresses inside the erase window */
        if (d == 0x30) {
            uint32_t lo = 0, len = 0; fl_sector(c, a, &lo, &len);
            memset(c->flash + lo, 0xFF, len);
            if (c->fl_erase < 64) { c->fl_erase_addr[c->fl_erase] = lo; c->fl_erase_len[c->fl_erase] = len; }
            c->fl_erase++; return;
        }
        c->fl_step = 0; fl_write(c, a, v, word); c->flash_writes--; return;
    }
    c->fl_step = 0;
}
static inline int fl_id(Cpu *c, uint32_t a, uint16_t *v) {
    if (!c->fl_on || c->fl_mode != 2) return 0;
    uint32_t o = a & 0xFF;
    *v = o == 0 ? 0x0001 : o == 2 ? c->fl_dev : 0;
    return 1;
}
static void pw8(Cpu *c, uint32_t a, uint8_t v) {
    if (g_won) wmap(c, a, 1);
    if (XR6(c, a)) { c->iram[a] = v; return; }
    if ((a & ~1u) == 0xF024 && g_xhi && (c->iram[0xFF12] & 0x04)) return;   /* XPERCON locked while SYSCON.XPEN = 1 (UM 9.?) */
    if (a < 0x10000) {
        if (a >= 0xE000) {
            uint32_t aw = a & ~1u;
            if (aw == 0xFFA0) {
                uint16_t old = r16i(c, aw);
                uint16_t nw = (a & 1) ? ((old & 0x00FF) | (v << 8)) : ((old & 0xFF00) | v);
                adcon_write(c, aw, nw, 1 + (a & 1));
                return;
            }
            if (a >= 0xF000 && c->hook_w[(aw - 0xF000) >> 1]) {
                uint16_t old = r16i(c, aw);
                uint16_t nw = (a & 1) ? ((old & 0x00FF) | (v << 8)) : ((old & 0xFF00) | v);
                c->wr_cb(aw, nw, 1 + (a & 1));
                return;
            }
            if (is_can_mcr(a)) v = can_mcr_byte(c->iram[a], v);
            c->iram[a] = v;
            return;
        }
        fl_write(c, a, v, 0);
        return;
    }
    if (a >= g_eb && a < g_eb + g_es) { c->ext[a - g_eb] = v; return; }
    if (a - g_db < g_ds) { g_dev[a - g_db] = v; return; }
    if (a >= g_fb && a - g_fb < c->flash_size) { fl_write(c, a - g_fb, v, 0); return; }
    c->unmapped++;
}

static void pw16(Cpu *c, uint32_t a, uint16_t v) {
    a &= ~1u;
    if (g_won) wmap(c, a, 2);
    if (XR6(c, a)) { c->iram[a] = v & 0xFF; c->iram[a + 1] = v >> 8; return; }
    if (a == 0xF024 && g_xhi && (c->iram[0xFF12] & 0x04)) return;             /* XPERCON locked while SYSCON.XPEN = 1 */
    if (a < 0x10000) {
        if (a >= 0xE000) {
            if (a == 0xFFA0) { adcon_write(c, a, v, 3); return; }
            if (a >= 0xF000 && c->hook_w[(a - 0xF000) >> 1]) { c->wr_cb(a, v, 3); return; }
            if (is_can_mcr(a)) {
                c->iram[a] = can_mcr_byte(c->iram[a], v & 0xFF);
                c->iram[a + 1] = can_mcr_byte(c->iram[a + 1], v >> 8);
                return;
            }
            c->iram[a] = v & 0xFF; c->iram[a + 1] = v >> 8;
            return;
        }
        fl_write(c, a, v, 1);
        return;
    }
    if (a >= g_eb && a < g_eb + g_es) { uint32_t o = a - g_eb; c->ext[o] = v & 0xFF; c->ext[o + 1] = v >> 8; return; }
    if (a - g_db < g_ds) { uint32_t o = a - g_db; g_dev[o] = v & 0xFF; g_dev[(o + 1) % 0x1000] = v >> 8; return; }
    if (a >= g_fb && a - g_fb < c->flash_size) { fl_write(c, a - g_fb, v, 1); return; }
    c->unmapped++;
}

static inline uint32_t data_addr(Cpu *c, uint32_t a16) {
    a16 &= 0xFFFF;
    if (c->ext_count) {
        if (c->ext_kind == 1) return ((c->ext_val & 0x3FF) << 14) | (a16 & 0x3FFF);
        if (c->ext_kind == 2) return ((c->ext_val & 0xFF) << 16) | a16;
    }
    uint16_t dpp = r16i(c, DPP0 + ((a16 >> 14) << 1));
    return ((uint32_t)(dpp & 0x3FF) << 14) | (a16 & 0x3FFF);
}
#define MR16(a) pr16(c, data_addr(c, (a)))
#define MR8(a) pr8(c, data_addr(c, (a)))
#define MW16(a, v) pw16(c, data_addr(c, (a)), (v))
#define MW8(a, v) pw8(c, data_addr(c, (a)), (v))

static inline uint32_t cpv(Cpu *c) { return r16i(c, CPR); }
#define R(n) pr16(c, cpv(c) + 2 * (n))
#define SETR(n, v) pw16(c, cpv(c) + 2 * (n), (v))
#define RB(n) pr8(c, cpv(c) + (n))
#define SETRB(n, v) pw8(c, cpv(c) + (n), (v))

static inline uint32_t reg_addr(Cpu *c, int r, int byte) {
    if (r >= 0xF0) return byte ? cpv(c) + (r & 0xF) : cpv(c) + 2 * (r & 0xF);
    if (c->ext_esfr && c->ext_count) return 0xF000 + 2 * r;
    return 0xFE00 + 2 * r;
}
#define REG_R16(r) pr16(c, reg_addr(c, (r), 0))
#define REG_W16(r, v) pw16(c, reg_addr(c, (r), 0), (v))
#define REG_R8(r) pr8(c, reg_addr(c, (r), 1))
#define REG_W8(r, v) pw8(c, reg_addr(c, (r), 1), (v))

static inline uint32_t bitoff_addr(Cpu *c, int b) {
    if (b < 0x80) return 0xFD00 + 2 * b;
    if (b < 0xF0) {
        if (c->ext_esfr && c->ext_count) return 0xF100 + 2 * (b & 0x7F);
        return 0xFF00 + 2 * (b & 0x7F);
    }
    return cpv(c) + 2 * (b & 0xF);
}

static inline uint16_t psw(Cpu *c) { return r16i(c, PSWR); }
static inline void set_psw(Cpu *c, uint16_t v) { w16i(c, PSWR, v); }

static void push(Cpu *c, uint16_t v) {
    uint16_t sp = (r16i(c, SPR) - 2) & 0xFFFF;
    w16i(c, SPR, sp);
    pw16(c, sp, v);
    if ((c->strict & 1) && !c->in_trap && sp < r16i(c, STKOV)) c->pend_trap |= 0x4000;    /* STKOF */
}
static uint16_t pop(Cpu *c) {
    uint16_t sp = r16i(c, SPR);
    uint16_t v = pr16(c, sp);
    w16i(c, SPR, (sp + 2) & 0xFFFF);
    if ((c->strict & 1) && ((sp + 2) & 0xFFFF) > r16i(c, STKUN)) c->pend_trap |= 0x2000;   /* STKUF */
    return v;
}
static inline int seg_enabled(Cpu *c) { return !(r16i(c, SYSCON) & 0x0800); }

static int cond(Cpu *c, int cc) {
    uint8_t p = c->iram[PSWR];
    int N = p & 1, C = (p >> 1) & 1, V = (p >> 2) & 1, Z = (p >> 3) & 1, E = (p >> 4) & 1;
    switch (cc) {
    case 0: return 1;
    case 1: return !(Z || E);
    case 2: return Z;
    case 3: return !Z;
    case 4: return V;
    case 5: return !V;
    case 6: return N;
    case 7: return !N;
    case 8: return C;
    case 9: return !C;
    case 0xA: return !(Z || (N ^ V));
    case 0xB: return Z || (N ^ V);
    case 0xC: return N ^ V;
    case 0xD: return !(N ^ V);
    case 0xE: return !(Z || C);
    default: return Z || C;
    }
}

static void raise_trap(Cpu *c, int num, int ilvl) {
    uint16_t p = psw(c);
    c->in_trap = 1;
    push(c, p);
    if (seg_enabled(c)) { push(c, r16i(c, CSPR)); w16i(c, CSPR, 0); }
    push(c, c->ip);
    if (ilvl >= 0) p = (p & 0x0FFF) | (ilvl << 12);
    set_psw(c, p & ~F_MULIP);
    c->ip = (num * 4) & 0xFFFF;
    c->ext_count = 0;
    c->in_trap = 0;
}
/* hardware trap (UM 5.9): flag in TFR (0xFFAC), PSW/CSP/IP pushed, CPU level 15 */
static void hw_trap(Cpu *c, uint16_t flag, int num) {
    w16i(c, 0xFFAC, r16i(c, 0xFFAC) | flag);
    raise_trap(c, num, 15);
}
static int protected_ok(int op, int b1, uint32_t w2) { return b1 == (~op & 0xFF) && w2 == (uint32_t)(op | op << 8); }

/* ---------------------------------------------------------------- ALU */
static inline void setf(Cpu *c, uint8_t bits) { c->iram[PSWR] = (c->iram[PSWR] & ~FLAGS & 0xFF) | bits; }

static uint32_t alu(Cpu *c, int op, uint32_t a, uint32_t b, int byte, int *wb) {
    uint32_t mask = byte ? 0xFF : 0xFFFF, sign = byte ? 0x80 : 0x8000;
    uint8_t p = c->iram[PSWR];
    int cin = (p >> 1) & 1;
    uint8_t E = (b == sign) ? F_E : 0;
    *wb = 1;
    if (op == 0 || op == 1) {
        int cc = op == 1 ? cin : 0;
        uint32_t r = a + b + cc, res = r & mask;
        uint8_t C = r > mask ? F_C : 0;
        uint8_t V = ((a ^ res) & (b ^ res) & sign) ? F_V : 0;
        uint8_t Z = res == 0 ? F_Z : 0;
        if (op == 1 && !(p & F_Z)) Z = 0;
        uint8_t N = (res & sign) ? F_N : 0;
        c->iram[PSWR] = (p & ~FLAGS & 0xFF) | E | Z | V | C | N;
        return res;
    }
    if (op == 2 || op == 3 || op == 4) {
        int cc = op == 3 ? cin : 0;
        int32_t r = (int32_t)a - (int32_t)b - cc;
        uint32_t res = (uint32_t)r & mask;
        uint8_t C = r < 0 ? F_C : 0;
        uint8_t V = ((a ^ b) & (a ^ res) & sign) ? F_V : 0;
        uint8_t Z = res == 0 ? F_Z : 0;
        if (op == 3 && !(p & F_Z)) Z = 0;
        uint8_t N = (res & sign) ? F_N : 0;
        c->iram[PSWR] = (p & ~FLAGS & 0xFF) | E | Z | V | C | N;
        *wb = op != 4;
        return res;
    }
    uint32_t res = op == 5 ? (a ^ b) : op == 6 ? (a & b) : (a | b);
    c->iram[PSWR] = (p & ~FLAGS & 0xFF) | E | (res == 0 ? F_Z : 0) | ((res & sign) ? F_N : 0);
    return res;
}

static inline void mov_flags(Cpu *c, uint32_t v, int byte) {
    uint32_t sign = byte ? 0x80 : 0x8000;
    uint8_t p = c->iram[PSWR];
    c->iram[PSWR] = (p & ~(F_E | F_Z | F_N) & 0xFF) | (v == sign ? F_E : 0) | (v == 0 ? F_Z : 0) | ((v & sign) ? F_N : 0);
}
static inline void bit_flags(Cpu *c, int prev) { setf(c, prev ? F_N : F_Z); }
static inline void bit2_flags(Cpu *c, int x, int y) {
    setf(c, (!(x || y) ? F_Z : 0) | ((x || y) ? F_V : 0) | ((x && y) ? F_C : 0) | ((x ^ y) ? F_N : 0));
}
static inline int read_bit(Cpu *c, int boff, int pos) { return (pr16(c, bitoff_addr(c, boff)) >> pos) & 1; }
static inline void write_bit(Cpu *c, int boff, int pos, int val) {
    uint32_t a = bitoff_addr(c, boff);
    uint16_t w = pr16(c, a);
    w = val ? (w | (1 << pos)) : (w & ~(1 << pos));
    pw16(c, a, w);
}

static void shift(Cpu *c, int kind, int n, int cnt) {
    uint32_t v = R(n);
    int C = 0, V = 0;
    cnt &= 0xF;
    for (int i = 0; i < cnt; i++) {
        if (kind == 0) { C = v >> 15; v = ((v << 1) | C) & 0xFFFF; }
        else if (kind == 1) { V |= C; C = v & 1; v = (v >> 1) | (C << 15); }
        else if (kind == 2) { C = v >> 15; v = (v << 1) & 0xFFFF; }
        else if (kind == 3) { V |= C; C = v & 1; v >>= 1; }
        else { V |= C; C = v & 1; v = (v >> 1) | (v & 0x8000); }
    }
    SETR(n, v);
    uint8_t f = (v == 0 ? F_Z : 0) | ((v & 0x8000) ? F_N : 0) | (C ? F_C : 0);
    if (kind == 1 || kind == 3 || kind == 4) f |= V ? F_V : 0;
    setf(c, f);
}

static inline int sx8(int v) { return v & 0x80 ? v - 0x100 : v; }
static inline int32_t sx16(uint32_t v) { return v & 0x8000 ? (int32_t)v - 0x10000 : (int32_t)v; }

static void do_div(Cpu *c, int n, int kind) {
    uint32_t d = R(n);
    uint32_t md = ((uint32_t)r16i(c, MDH) << 16) | r16i(c, MDL);
    uint32_t mdl = r16i(c, MDL);
    int V = 0;
    int64_t q = 0, rem = 0;
    if (d == 0) V = F_V;
    else if (kind == 0) {
        int64_t a = sx16(mdl), b = sx16(d);
        q = a / b; rem = a - q * b;
        if (q < -0x8000 || q > 0x7FFF) V = F_V;
    } else if (kind == 1) { q = mdl / d; rem = mdl % d; }
    else if (kind == 2) {
        int64_t a = (int32_t)md, b = sx16(d);
        q = a / b; rem = a - q * b;
        if (q < -0x8000 || q > 0x7FFF) V = F_V;
    } else {
        q = md / d; rem = md % d;
        if (q > 0xFFFF) V = F_V;
    }
    uint16_t qq = (uint16_t)(q & 0xFFFF), rr = (uint16_t)(rem & 0xFFFF);
    if (!V || d != 0) { w16i(c, MDL, qq); w16i(c, MDH, rr); }
    setf(c, V | (qq == 0 ? F_Z : 0) | ((qq & 0x8000) ? F_N : 0));
}

static uint8_t SIZE[256];
static void init_sizes(void) {
    for (int i = 0; i < 256; i++) SIZE[i] = 2;
    int four1[] = {0x02,0x03,0x04,0x05,0x06,0x07,0x0A,0x1A,0x2A,0x3A,0x4A,0x5A,0x6A,0x7A};
    for (unsigned i = 0; i < sizeof four1 / sizeof *four1; i++) SIZE[four1[i]] = 4;
    for (int hi = 0; hi < 0x80; hi += 0x10)
        for (int lo = 2; lo <= 7; lo++) SIZE[hi | lo] = 4;
    int four2[] = {0x82,0x84,0x86,0x87,0x8A,0x92,0x94,0x96,0x97,0x9A,0xA2,0xA4,0xA5,0xA6,0xA7,0xAA,0xB2,0xB4,0xB5,0xB6,0xB7,0xBA,
                   0xC2,0xC4,0xC5,0xC6,0xCA,0xD2,0xD4,0xD5,0xD6,0xD7,0xDA,0xE2,0xE4,0xE6,0xE7,0xEA,0xF2,0xF3,0xF4,0xF6,0xF7,0xFA};
    for (unsigned i = 0; i < sizeof four2 / sizeof *four2; i++) SIZE[four2[i]] = 4;
    SIZE[0x44] = 2; SIZE[0x45] = 2;
}

static void cmp_step(Cpu *c, int n, uint32_t b, int delta) {
    uint32_t a = R(n);
    int wb;
    alu(c, 4, a, b & 0xFFFF, 0, &wb);
    SETR(n, (a + delta) & 0xFFFF);
}

static void ext_flags(Cpu *c, uint32_t src8, int sgn) {
    uint8_t p = c->iram[PSWR];
    uint8_t f = src8 == 0 ? F_Z : 0;
    if (sgn && (src8 & 0x80)) f |= F_N;
    c->iram[PSWR] = (p & ~(F_E | F_Z | F_N) & 0xFF) | f;
}

static int alu_valid(int op) {
    int hi = op >> 4, lo = op & 0xF;
    if (op >= 0x80 || lo > 9) return 0;
    if (hi == 4 && (lo == 4 || lo == 5)) return 0;
    return 1;
}

/* execute one instruction; returns 0 ok, else status */
static void soft_reset(Cpu *c);
static int step(Cpu *c) {
    uint32_t pc = c->ip;
    uint32_t base = (uint32_t)c->iram[CSPR] << 16;
    uint32_t ph = base | pc;
    if ((c->strict & 2) && (pc & 1)) { hw_trap(c, 0x0002, 0x0A); return 0; }      /* ILLINA: IP pushed = odd target */
    if (c->prof && ph < 0x100000) c->prof[ph >> 1]++;
    c->last_pc[c->last_i++ & 63] = ph;
    int op = pr8(c, ph), b1 = pr8(c, ph + 1);
    c->ext_loaded = 0;
    c->icount++;
    int size = SIZE[op];
    uint32_t w2 = size == 4 ? pr16(c, base | ((pc + 2) & 0xFFFF)) : 0;
    c->ip = (pc + size) & 0xFFFF;
    int n = b1 >> 4, m = b1 & 0xF, wb;
    uint32_t v, a, p2, r;

    if (alu_valid(op)) {
        int aop = op >> 4, byte = op & 1, mode = op & 0xF;
        if (mode <= 1) {
            if (byte) { r = alu(c, aop, RB(n), RB(m), 1, &wb); if (wb) SETRB(n, r); }
            else { r = alu(c, aop, R(n), R(m), 0, &wb); if (wb) SETR(n, r); }
        } else if (mode <= 3) {
            if (byte) { r = alu(c, aop, REG_R8(b1), MR8(w2), 1, &wb); if (wb) REG_W8(b1, r); }
            else { r = alu(c, aop, REG_R16(b1), MR16(w2), 0, &wb); if (wb) REG_W16(b1, r); }
        } else if (mode <= 5) {
            if (byte) { r = alu(c, aop, MR8(w2), REG_R8(b1), 1, &wb); if (wb) MW8(w2, r); }
            else { r = alu(c, aop, MR16(w2), REG_R16(b1), 0, &wb); if (wb) MW16(w2, r); }
        } else if (mode <= 7) {
            if (byte) { r = alu(c, aop, REG_R8(b1), w2 & 0xFF, 1, &wb); if (wb) REG_W8(b1, r); }
            else { r = alu(c, aop, REG_R16(b1), w2, 0, &wb); if (wb) REG_W16(b1, r); }
        } else {
            uint32_t src;
            if (m & 8) {
                int i = m & 3;
                uint32_t ptr = R(i);
                src = byte ? MR8(ptr) : MR16(ptr);
                if (m & 4) SETR(i, (ptr + (byte ? 1 : 2)) & 0xFFFF);
            } else src = m & 7;
            if (byte) { r = alu(c, aop, RB(n), src, 1, &wb); if (wb) SETRB(n, r); }
            else { r = alu(c, aop, R(n), src, 0, &wb); if (wb) SETR(n, r); }
        }
        goto done;
    }
    if ((op & 0xF) == 0xE) { int q = op >> 4; int prev = read_bit(c, b1, q); bit_flags(c, prev); write_bit(c, b1, q, 0); goto done; }   /* flags first: an explicit PSW-bit write wins (PBL queue 0xAA0: BCLR PSW.3) */
    if ((op & 0xF) == 0xF) { int q = op >> 4; int prev = read_bit(c, b1, q); bit_flags(c, prev); write_bit(c, b1, q, 1); goto done; }
    if ((op & 0xF) == 0xD) { if (cond(c, op >> 4)) c->ip = (c->ip + 2 * sx8(b1)) & 0xFFFF; goto done; }

    switch (op) {
    case 0x0A: { uint32_t mask = w2 & 0xFF, data = w2 >> 8; a = bitoff_addr(c, b1); v = pr16(c, a);
        uint32_t lo = ((v & 0xFF) & ~mask & 0xFF) | data; v = (v & 0xFF00) | (lo & 0xFF); pw16(c, a, v);
        setf(c, (v == 0 ? F_Z : 0) | ((v & 0x8000) ? F_N : 0)); break; }
    case 0x1A: { uint32_t data = w2 & 0xFF, mask = w2 >> 8; a = bitoff_addr(c, b1); v = pr16(c, a);
        uint32_t hi = (((v >> 8) & ~mask) & 0xFF) | data; v = (v & 0x00FF) | ((hi & 0xFF) << 8); pw16(c, a, v);
        setf(c, (v == 0 ? F_Z : 0) | ((v & 0x8000) ? F_N : 0)); break; }
    case 0x2A: case 0x3A: case 0x4A: case 0x5A: case 0x6A: case 0x7A: {
        int QQ = b1, ZZ = w2 & 0xFF, qz = w2 >> 8, q = qz >> 4, z = qz & 0xF;
        int src = read_bit(c, QQ, q), dst = read_bit(c, ZZ, z);
        if (op == 0x2A) bit2_flags(c, dst, src);
        else if (op == 0x3A) { bit_flags(c, src); write_bit(c, ZZ, z, src ^ 1); }
        else if (op == 0x4A) { bit_flags(c, src); write_bit(c, ZZ, z, src); }
        else if (op == 0x5A) { bit2_flags(c, dst, src); write_bit(c, ZZ, z, dst | src); }
        else if (op == 0x6A) { bit2_flags(c, dst, src); write_bit(c, ZZ, z, dst & src); }
        else { bit2_flags(c, dst, src); write_bit(c, ZZ, z, dst ^ src); }
        break; }
    case 0x0B: case 0x1B: {
        uint32_t x = R(n), y = R(m); int Vf; uint32_t res;
        if (op == 0x0B) { int64_t rr = (int64_t)sx16(x) * sx16(y); Vf = (rr < -0x8000 || rr > 0x7FFF) ? F_V : 0; res = (uint32_t)rr; }
        else { uint64_t rr = (uint64_t)x * y; Vf = rr > 0xFFFF ? F_V : 0; res = (uint32_t)rr; }
        w16i(c, MDH, res >> 16); w16i(c, MDL, res & 0xFFFF);
        setf(c, Vf | (res == 0 ? F_Z : 0) | ((res & 0x80000000u) ? F_N : 0)); break; }
    case 0x4B: do_div(c, m, 0); break;
    case 0x5B: do_div(c, m, 1); break;
    case 0x6B: do_div(c, m, 2); break;
    case 0x7B: do_div(c, m, 3); break;
    case 0x2B: { uint32_t x = R(m), src0 = x; int cnt = 0;
        if (x) while (!(x & 0x8000) && cnt < 15) { x = (x << 1) & 0xFFFF; cnt++; }
        SETR(n, cnt); setf(c, src0 == 0 ? F_Z : 0); break; }
    case 0x0C: shift(c, 0, n, R(m)); break;
    case 0x1C: shift(c, 0, m, n); break;
    case 0x2C: shift(c, 1, n, R(m)); break;
    case 0x3C: shift(c, 1, m, n); break;
    case 0x4C: shift(c, 2, n, R(m)); break;
    case 0x5C: shift(c, 2, m, n); break;
    case 0x6C: shift(c, 3, n, R(m)); break;
    case 0x7C: shift(c, 3, m, n); break;
    case 0xAC: shift(c, 4, n, R(m)); break;
    case 0xBC: shift(c, 4, m, n); break;
    case 0x80: cmp_step(c, m, n, 1); break;
    case 0x90: cmp_step(c, m, n, 2); break;
    case 0xA0: cmp_step(c, m, n, -1); break;
    case 0xB0: cmp_step(c, m, n, -2); break;
    case 0x86: cmp_step(c, m, w2, 1); break;
    case 0x96: cmp_step(c, m, w2, 2); break;
    case 0xA6: cmp_step(c, m, w2, -1); break;
    case 0xB6: cmp_step(c, m, w2, -2); break;
    case 0x82: cmp_step(c, m, MR16(w2), 1); break;
    case 0x92: cmp_step(c, m, MR16(w2), 2); break;
    case 0xA2: cmp_step(c, m, MR16(w2), -1); break;
    case 0xB2: cmp_step(c, m, MR16(w2), -2); break;
    case 0x81: r = alu(c, 2, 0, R(n), 0, &wb); SETR(n, r); break;
    case 0xA1: r = alu(c, 2, 0, RB(n), 1, &wb); SETRB(n, r); break;
    case 0x91: v = R(n); r = (~v) & 0xFFFF; SETR(n, r);
        setf(c, (v == 0x8000 ? F_E : 0) | (r == 0 ? F_Z : 0) | ((r & 0x8000) ? F_N : 0)); break;
    case 0xB1: v = RB(n); r = (~v) & 0xFF; SETRB(n, r);
        setf(c, (v == 0x80 ? F_E : 0) | (r == 0 ? F_Z : 0) | ((r & 0x80) ? F_N : 0)); break;
    case 0xF0: v = R(m); mov_flags(c, v, 0); SETR(n, v); break;
    case 0xF1: v = RB(m); mov_flags(c, v, 1); SETRB(n, v); break;
    case 0xE0: v = n; mov_flags(c, v, 0); SETR(m, v); break;
    case 0xE1: v = n; mov_flags(c, v, 1); SETRB(m, v); break;
    case 0xE6: mov_flags(c, w2, 0); REG_W16(b1, w2); break;
    case 0xE7: v = w2 & 0xFF; mov_flags(c, v, 1); REG_W8(b1, v); break;
    case 0xA8: v = MR16(R(m)); mov_flags(c, v, 0); SETR(n, v); break;
    case 0xA9: v = MR8(R(m)); mov_flags(c, v, 1); SETRB(n, v); break;
    case 0x98: p2 = R(m); v = MR16(p2); SETR(m, (p2 + 2) & 0xFFFF); mov_flags(c, v, 0); SETR(n, v); break;
    case 0x99: p2 = R(m); v = MR8(p2); SETR(m, (p2 + 1) & 0xFFFF); mov_flags(c, v, 1); SETRB(n, v); break;
    case 0xB8: v = R(n); mov_flags(c, v, 0); MW16(R(m), v); break;
    case 0xB9: v = RB(n); mov_flags(c, v, 1); MW8(R(m), v); break;
    case 0x88: p2 = (R(m) - 2) & 0xFFFF; SETR(m, p2); v = R(n); mov_flags(c, v, 0); MW16(p2, v); break;
    case 0x89: p2 = (R(m) - 1) & 0xFFFF; SETR(m, p2); v = RB(n); mov_flags(c, v, 1); MW8(p2, v); break;
    case 0xC8: v = MR16(R(m)); mov_flags(c, v, 0); MW16(R(n), v); break;
    case 0xC9: v = MR8(R(m)); mov_flags(c, v, 1); MW8(R(n), v); break;
    case 0xD8: v = MR16(R(m)); mov_flags(c, v, 0); p2 = R(n); MW16(p2, v); SETR(n, (p2 + 2) & 0xFFFF); break;
    case 0xD9: v = MR8(R(m)); mov_flags(c, v, 1); p2 = R(n); MW8(p2, v); SETR(n, (p2 + 1) & 0xFFFF); break;
    case 0xE8: p2 = R(m); v = MR16(p2); SETR(m, (p2 + 2) & 0xFFFF); mov_flags(c, v, 0); MW16(R(n), v); break;
    case 0xE9: p2 = R(m); v = MR8(p2); SETR(m, (p2 + 1) & 0xFFFF); mov_flags(c, v, 1); MW8(R(n), v); break;
    case 0xD4: v = MR16((R(m) + w2) & 0xFFFF); mov_flags(c, v, 0); SETR(n, v); break;
    case 0xF4: v = MR8((R(m) + w2) & 0xFFFF); mov_flags(c, v, 1); SETRB(n, v); break;
    case 0xC4: v = R(n); mov_flags(c, v, 0); MW16((R(m) + w2) & 0xFFFF, v); break;
    case 0xE4: v = RB(n); mov_flags(c, v, 1); MW8((R(m) + w2) & 0xFFFF, v); break;
    case 0x84: v = MR16(w2); mov_flags(c, v, 0); MW16(R(m), v); break;
    case 0xA4: v = MR8(w2); mov_flags(c, v, 1); MW8(R(m), v); break;
    case 0x94: v = MR16(R(m)); mov_flags(c, v, 0); MW16(w2, v); break;
    case 0xB4: v = MR8(R(m)); mov_flags(c, v, 1); MW8(w2, v); break;
    case 0xF2: v = MR16(w2); mov_flags(c, v, 0); REG_W16(b1, v); break;
    case 0xF3: v = MR8(w2); mov_flags(c, v, 1); REG_W8(b1, v); break;
    case 0xF6: v = REG_R16(b1); mov_flags(c, v, 0); MW16(w2, v); break;
    case 0xF7: v = REG_R8(b1); mov_flags(c, v, 1); MW8(w2, v); break;
    case 0xC0: v = RB(n); ext_flags(c, v, 0); SETR(m, v); break;
    case 0xD0: v = RB(n); ext_flags(c, v, 1); SETR(m, v | ((v & 0x80) ? 0xFF00 : 0)); break;
    case 0xC2: v = MR8(w2); ext_flags(c, v, 0); REG_W16(b1, v); break;
    case 0xD2: v = MR8(w2); ext_flags(c, v, 1); REG_W16(b1, v | ((v & 0x80) ? 0xFF00 : 0)); break;
    case 0xC5: v = REG_R8(b1); ext_flags(c, v, 0); MW16(w2, v); break;
    case 0xD5: v = REG_R8(b1); ext_flags(c, v, 1); MW16(w2, v | ((v & 0x80) ? 0xFF00 : 0)); break;
    case 0xEA: if (cond(c, n)) c->ip = w2; break;
    case 0x9C: if (cond(c, n)) c->ip = R(m); break;
    case 0xFA: w16i(c, CSPR, b1); c->ip = w2; break;
    case 0xCA: if (cond(c, n)) { push(c, c->ip); c->ip = w2; } break;
    case 0xAB: if (cond(c, n)) { uint32_t t = R(m); push(c, c->ip); c->ip = t; } break;
    case 0xBB: push(c, c->ip); c->ip = (c->ip + 2 * sx8(b1)) & 0xFFFF; break;
    case 0xDA: push(c, r16i(c, CSPR)); push(c, c->ip); w16i(c, CSPR, b1); c->ip = w2; break;
    case 0xE2: v = REG_R16(b1); mov_flags(c, v, 0); push(c, v); push(c, c->ip); c->ip = w2; break;
    case 0x8A: case 0x9A: case 0xAA: case 0xBA: {
        int rel = w2 & 0xFF, q = w2 >> 12, bit = read_bit(c, b1, q), take;
        if (op == 0x8A) take = bit;
        else if (op == 0x9A) take = !bit;
        else if (op == 0xAA) { take = bit; bit_flags(c, bit); if (bit) write_bit(c, b1, q, 0); }
        else { take = !bit; bit_flags(c, bit); if (!bit) write_bit(c, b1, q, 1); }
        if (take) c->ip = (c->ip + 2 * sx8(rel)) & 0xFFFF;
        break; }
    case 0x9B: raise_trap(c, (b1 >> 1) & 0x7F, -1); break;
    case 0xCB: c->ip = pop(c); break;
    case 0xDB: c->ip = pop(c); w16i(c, CSPR, pop(c) & 0xFF); break;
    case 0xEB: c->ip = pop(c); v = pop(c); mov_flags(c, v, 0); REG_W16(b1, v); break;
    case 0xFB: c->ip = pop(c); if (seg_enabled(c)) w16i(c, CSPR, pop(c) & 0xFF); set_psw(c, pop(c)); break;
    case 0xEC: v = REG_R16(b1); mov_flags(c, v, 0); push(c, v); break;
    case 0xFC: v = pop(c); mov_flags(c, v, 0); REG_W16(b1, v); break;
    case 0xC6: push(c, REG_R16(b1)); REG_W16(b1, w2); break;
    case 0xD6: v = MR16(w2); push(c, REG_R16(b1)); REG_W16(b1, v); break;
    case 0xCC: break;
    case 0xA5: case 0xA7: case 0x87: case 0xB5:
        if ((c->strict & 2) && !protected_ok(op, b1, w2)) { c->ip = pc; hw_trap(c, 0x0008, 0x0A); return 0; }   /* PRTFLT */
        if (op == 0xB5) c->einit = 1;
        if (op == 0xA7) {                            /* SRVWDT: longest gap between services */
            if (c->wdt_last && c->states - c->wdt_last > c->wdt_maxgap) c->wdt_maxgap = c->states - c->wdt_last;
            c->wdt_last = c->states; c->wdt_count++;
        }
        if (op == 0x87 && (c->strict & 4)) c->idle = 1;
        break;
    case 0xB7:
        if ((c->strict & 2) && !protected_ok(op, b1, w2)) { c->ip = pc; hw_trap(c, 0x0008, 0x0A); return 0; }
        if (c->ignore_srst == 2) {                   /* real software reset (tester / bootloader work) */
            int i = c->srst_count & 63;
            c->srst_pc[i] = ph; c->srst_r4[i] = R(4); c->srst_r12[i] = R(12); c->srst_ret[i] = 0;
            c->srst_ic[i] = c->icount; c->srst_count++;
            soft_reset(c);
            return 0;
        }
        if (c->ignore_srst) {
            int i = c->srst_count & 63;
            c->srst_pc[i] = ph; c->srst_r4[i] = R(4); c->srst_r12[i] = R(12);
            { uint16_t sp = r16i(c, SPR); c->srst_ret[i] = ((uint32_t)r16i(c, (sp + 2) & 0xFFFF) << 16) | r16i(c, sp); } c->srst_ic[i] = c->icount;
            c->srst_count++;
        } else { c->status = 1; c->status_pc = ph; return 1; }
        break;
    case 0x97: c->status = 4; c->status_pc = ph; return 4;
    case 0xD1: c->ext_loaded = 1; c->ext_count = ((b1 >> 4) & 3) + 1; c->ext_kind = 0; c->ext_esfr = (b1 & 0x80) != 0; break;
    case 0xDC: { c->ext_loaded = 1; int sub = b1 >> 6; c->ext_count = ((b1 >> 4) & 3) + 1;
        c->ext_kind = (sub == 0 || sub == 2) ? 2 : 1; c->ext_val = R(m); c->ext_esfr = sub >= 2; break; }
    case 0xD7: { c->ext_loaded = 1; int sub = b1 >> 6; c->ext_count = ((b1 >> 4) & 3) + 1;
        if (sub == 0 || sub == 2) { c->ext_kind = 2; c->ext_val = w2 & 0xFF; } else { c->ext_kind = 1; c->ext_val = w2 & 0x3FF; }
        c->ext_esfr = sub >= 2; break; }
    default:
        if (c->strict & 2) { c->ip = pc; hw_trap(c, 0x0080, 0x0A); return 0; }   /* UNDOPC: IP pushed = this instruction */
        c->status = 2; c->status_pc = ph; return 2;
    }
done:
    if (!c->ext_loaded && c->ext_count) {
        c->ext_count--;
        if (c->ext_count == 0) { c->ext_kind = 0; c->ext_esfr = 0; }
    }
    if (c->pend_trap) {                        /* class A: overflow before underflow (UM table 5-2) */
        uint16_t f = c->pend_trap; c->pend_trap = 0;
        if (f & 0x4000) hw_trap(c, 0x4000, 0x04); else hw_trap(c, 0x2000, 0x06);
    }
    return 0;
}

/* ------------------------------------------------------------ peripherals */
/* interrupt control regs in the same order as periph.IC_VEC (tie-break) */
static const uint16_t IC_ADDR[] = {
    0xFF78,0xFF7A,0xFF7C,0xFF7E,0xFF80,0xFF82,0xFF84,0xFF86,0xFF88,0xFF8A,0xFF8C,0xFF8E,0xFF90,0xFF92,0xFF94,0xFF96,
    0xF160,0xF162,0xF164,0xF166,0xF168,0xF16A,0xF16C,0xF16E,0xF170,0xF172,0xF174,0xF176,
    0xF178,0xF17A,0xF17C,0xF17E,0xF186,0xF18E,0xF196,0xF19E,0xF184,0xF18C,0xF194,0xF19C,
    0xFF9C,0xFF9E,0xFF60,0xFF62,0xFF64,0xFF66,0xFF68,0xFF6A,0xFF98,0xFF9A,0xFF6C,0xFF6E,0xFF70,0xFF72,0xFF74,0xFF76 };
static const uint8_t IC_V[] = {
    0x10,0x11,0x12,0x13,0x14,0x15,0x16,0x17,0x18,0x19,0x1A,0x1B,0x1C,0x1D,0x1E,0x1F,
    0x30,0x31,0x32,0x33,0x34,0x35,0x36,0x37,0x38,0x39,0x3A,0x3B,
    0x3C,0x3D,0x3E,0x3F,0x40,0x41,0x42,0x43,0x44,0x45,0x46,0x47,
    0x20,0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x29,0x2A,0x2B,0x2C,0x2D,0x2E,0x2F };
#define NIC (int)(sizeof IC_ADDR / sizeof *IC_ADDR)
static uint16_t VEC_IC[128];

static inline void set_ir(Cpu *c, uint32_t ic) { c->iram[ic] |= 0x80; }

static uint32_t cnt(Cpu *c, int key, uint32_t states, uint32_t div) {
    uint64_t f = c->frac[key] + states;
    uint32_t n = (uint32_t)(f / div);
    c->frac[key] = f % div;
    return n;
}

static const uint16_t CCM[8] = {0xFF52,0xFF54,0xFF56,0xFF58,0xFF22,0xFF24,0xFF26,0xFF28};
static inline uint32_t cc_reg(int n) { return n < 16 ? 0xFE80 + 2 * n : 0xFE60 + 2 * (n - 16); }
static inline uint32_t cc_ic(int n) {
    if (n < 16) return VEC_IC[0x10 + n];
    if (n < 29) return VEC_IC[0x30 + n - 16];
    return n == 29 ? 0xF184 : n == 30 ? 0xF18C : 0xF194;
}

static void capcom_compare(Cpu *c, int unit2, int tsel, uint32_t old, uint32_t raw_new, uint32_t nw) {
    int base = unit2 ? 16 : 0;
    for (int i = 0; i < 16; i++) {
        uint16_t ccm = r16i(c, CCM[(base + i) / 4]);
        int f = (ccm >> (4 * (i % 4))) & 0xF;
        if ((f & 7) < 4) continue;
        if (((f >> 3) & 1) != tsel) continue;
        int n = base + i;
        uint32_t cv = r16i(c, cc_reg(n));
        int hit = (old < cv && cv <= raw_new) || (raw_new > 0xFFFF && cv <= nw);
        if (hit) set_ir(c, cc_ic(n));
    }
}

/* ADWR (ADCON.9, wait for read): the next conversion waits until ADDAT has been
 * read (by the CPU or by PEC). Early ME7 (20FWHJ) relies on it: PEC ch3 moves a
 * 16-channel scan and a lost result trips reset 0x08. */
static void adclog(Cpu *c, int kind, int ch) {
    uint32_t *r = c->adclog[c->adclog_n++ & 255];
    r[0] = (uint32_t)c->icount; r[1] = (kind << 8) | (ch & 0xFF); r[2] = c->last_pc[(c->last_i - 1) & 63];
}
static void adc_next(Cpu *c) {
    if (!c->adwr_off && (r16i(c, 0xFFA0) & 0x200)) c->adc_wait = 1; else c->adc_busy = 60;
}
static void adc_done(Cpu *c) {
    uint16_t v = r16i(c, 0xFFA0);
    int mode = (v >> 4) & 3;
    int ch = mode >= 2 ? c->adc_scan_ch : (v & 0xF);
    w16i(c, 0xFEA0, (ch << 12) | (c->adc_in[ch] & 0x3FF));
    adclog(c, 1, ch);
    set_ir(c, 0xFF98);
    if (mode == 1) adc_next(c);
    else if (mode >= 2) {
        if (ch == 0) {
            if (mode == 3) { c->adc_scan_ch = v & 0xF; adc_next(c); }
            else w16i(c, 0xFFA0, v & ~0x180);
        } else { c->adc_scan_ch = ch - 1; adc_next(c); }
    } else w16i(c, 0xFFA0, v & ~0x180);
}

static void adcon_write(Cpu *c, uint32_t a, uint16_t v, int mask) {
    uint16_t old = r16i(c, a);
    if (mask != 3) v = mask == 1 ? ((old & ~0xFF) | (v & 0xFF)) : ((old & 0xFF) | (v & 0xFF00));
    w16i(c, a, v);
    /* start only on an ADST 0->1 edge: a BSET of ADCRQ (injection) mid-scan rewrites
     * ADST=1 and must not restart the scan (10J0MG 0xBA6E -> lost PEC results, reset 0x08) */
    if ((v & 0x80) && !(old & 0x80)) { adclog(c, 4, v & 0xF); c->adc_busy = 60; c->adc_wait = 0; c->adc_scan_ch = v & 0xF; w16i(c, a, v | 0x100); }
    if (v & 0x800) {                         /* ADCRQ: channel injection */
        uint16_t d2 = r16i(c, 0xF0A0);
        int ch = (d2 >> 12) & 0xF;
        w16i(c, 0xF0A0, (ch << 12) | (c->adc_in[ch] & 0x3FF));
        w16i(c, a, r16i(c, a) & ~0x800);
        set_ir(c, 0xFF9A);                   /* ADEIC: injection done */
    }
}

static void capture(Cpu *c, uint32_t mask, int falling) {
    for (int n = 0; n < 32; n++) {
        if (!(mask >> n & 1)) continue;
        uint16_t ccm = r16i(c, CCM[n / 4]);
        int f = (ccm >> (4 * (n % 4))) & 0xF, mode = f & 7;
        if (mode == 0 || mode >= 4) continue;
        if (falling ? !(mode & 2) : !(mode & 1)) continue;
        int tsel = f >> 3;
        uint32_t tmr = n < 16 ? (tsel ? 0xFE52 : 0xFE50) : (tsel ? 0xF052 : 0xF050);
        w16i(c, cc_reg(n), r16i(c, tmr));
        set_ir(c, cc_ic(n));
    }
}

/* CAPCOM timers in counter mode count external edges (T0IN/T7IN = crank) */
static void counter_edge(Cpu *c, int falling) {
    static const struct { uint16_t tmr, rel, con; int sh; uint16_t ic; int unit2, tsel; } CT[4] = {
        {0xFE50, 0xFE54, 0xFF50, 0, 0xFF9C, 0, 0}, {0xFE52, 0xFE56, 0xFF50, 8, 0xFF9E, 0, 1},
        {0xF050, 0xF054, 0xFF20, 0, 0xF17A, 1, 0}, {0xF052, 0xF056, 0xFF20, 8, 0xF17C, 1, 1}};
    for (int k = 0; k < 4; k++) {
        uint32_t cc = r16i(c, CT[k].con) >> CT[k].sh;
        if (!(cc & 0x40) || !(cc & 0x08)) continue;
        int sel = cc & 3;   /* 1 rising, 2 falling, 3 both (0 = T6 overflow, not modelled) */
        if (sel == 0) continue;
        if (falling ? !(sel & 2) : !(sel & 1)) continue;
        uint32_t old = r16i(c, CT[k].tmr), nw = old + 1;
        if (nw > 0xFFFF) { nw = r16i(c, CT[k].rel); set_ir(c, CT[k].ic); }
        w16i(c, CT[k].tmr, nw);
        capcom_compare(c, CT[k].unit2, CT[k].tsel, old, old + 1, nw);
    }
}

static void set_pin(Cpu *c, int port, int bits, int high) {
    if (high) c->pin_in[port] |= bits; else c->pin_in[port] &= ~bits;
}

static void cam2_eval(Cpu *c) {
    if (!c->cam2_on[0] && !c->cam2_on[1]) return;
    double pos = c->crank_slot + (c->crank_low ? 0.0 : -0.5) + c->crank_acc / c->crank_period;
    double ang = pos * 360.0 / c->crank_teeth;
    for (int i = 0; i < 2; i++) {
        if (!c->cam2_on[i]) continue;
        double a = fmod(ang + c->cam2_shift[i] + 1440.0, 720.0);
        int lvl = 0;
        for (int k = 0; k < c->cam2_n[i]; k++) {
            double lo = c->cam2_a[i][k], hi = c->cam2_b[i][k];
            if (lo <= hi ? (a >= lo && a < hi) : (a >= lo || a < hi)) { lvl = 1; break; }
        }
        if (lvl != c->cam2_level[i]) {
            c->cam2_level[i] = lvl;
            set_pin(c, c->cam2_port[i], c->cam2_bits[i], lvl);
            capture(c, c->cam2_mask[i], !lvl);
        }
    }
}

static void misfire_slot(Cpu *c) {
    if (c->mf_ncyl <= 0) { c->crank_mult = 1.0; return; }
    int n2 = 2 * c->crank_teeth, sl = n2 / c->mf_ncyl;
    int pos = ((c->crank_slot - c->mf_off) % n2 + n2) % n2, seg = pos / sl;
    if (seg >= c->mf_ncyl) { c->crank_mult = 1.0; return; }
    if (pos % sl == 0) {
        c->mf_rng = c->mf_rng * 1664525u + 1013904223u;
        c->mf_on_seg = ((c->mf_rng >> 8) / 16777216.0) < c->mf_prob[seg] ? seg : -1;
        if (c->mf_on_seg >= 0) c->mf_count[seg]++;
    }
    c->crank_mult = c->mf_on_seg == seg ? 1.0 + c->mf_amp * sin(3.141592653589793 * ((pos % sl) + 0.5) / sl) : 1.0;
}

static void crank_tick(Cpu *c, uint32_t states) {
    c->crank_acc += states;
    if (c->crank_mult <= 0.0) c->crank_mult = 1.0;
    double half;
    while (c->crank_acc >= (half = c->crank_period * c->crank_mult / 2)) {
        c->crank_acc -= half;
        int present = (c->crank_slot % c->crank_teeth) < c->crank_teeth - c->crank_missing;
        if (!c->crank_low) {
            /* start of slot: falling edge if tooth present */
            if (present) {
                set_pin(c, c->crank_port, c->crank_bits, 0);
                c->crank_low = 1;
                capture(c, c->crank_cc_mask, 1);
                counter_edge(c, 1);
                c->crank_edges++;
            } else c->crank_low = 2;   /* missing: stay high, mark half done */
        } else {
            if (c->crank_low == 1) {
                set_pin(c, c->crank_port, c->crank_bits, 1);
                capture(c, c->crank_cc_mask, 0);
                counter_edge(c, 0);
            }
            c->crank_low = 0;
            c->crank_slot = (c->crank_slot + 1) % (2 * c->crank_teeth);
            misfire_slot(c);
            if (c->cam_on) {
                int lvl = (c->crank_slot >= c->cam_slot_on && c->crank_slot < c->cam_slot_off);
                if (lvl != c->cam_level) {
                    c->cam_level = lvl;
                    set_pin(c, c->cam_port, c->cam_bits, lvl);
                    capture(c, c->cam_cc_mask, !lvl);
                }
            }
        }
    }
    cam2_eval(c);
}

static void pwm_tick(Cpu *c, uint32_t states) {
    for (int k = 0; k < 4; k++) {
        if (!c->pwm_on[k]) continue;
        c->pwm_acc[k] += states;
        for (;;) {
            double hi = c->pwm_period[k] * c->pwm_duty[k], lo = c->pwm_period[k] - hi;
            double need = c->pwm_level[k] ? hi : lo;
            if (c->pwm_acc[k] < need) break;
            c->pwm_acc[k] -= need;
            c->pwm_level[k] = !c->pwm_level[k];
            if (c->pwm_level[k] && c->pwm_seq_n[k] > 0) {        /* a new period starts */
                int i = c->pwm_seq_i[k] = (c->pwm_seq_i[k] + 1) % c->pwm_seq_n[k];
                c->pwm_period[k] = c->pwm_seq_p[k][i]; c->pwm_duty[k] = c->pwm_seq_d[k][i];
            }
            set_pin(c, c->pwm_port[k], c->pwm_bits[k], c->pwm_level[k]);
            capture(c, c->pwm_cc_mask[k], !c->pwm_level[k]);
        }
    }
}

/* On-chip PWM module (PWMCON0 0xFF30, PWMCON1 0xFF32, PTx 0xF030.., PPx 0xF038.., PWMIC 0xF17E).
 * Only the timing and the interrupt are modelled: a running channel x (PTRx) counts at fCPU
 * (PTIx = 0) or fCPU / 64 (PTIx = 1) up to PPx, edge-aligned (PMx = 0: period PPx + 1) or
 * centre-aligned (PMx = 1: period 2 x (PPx + 1)); each period sets PIRx and, with PIEx, raises
 * PWMIC. ME7 runs the cam solenoids on channels 0 / 1 and steps the cam controller in that
 * interrupt (50GPHJ 0x3FCE4: T1 time -> F2BC / F2BA, FD14.14 / .15). The pin levels are not
 * driven (the virtual car reads the duty from RAM). */
static void pwmmod_tick(Cpu *c, uint32_t states) {
    uint16_t con0 = r16i(c, 0xFF30), con1 = r16i(c, 0xFF32);
    if (!(con0 & 0x0F)) return;
    for (int x = 0; x < 4; x++) {
        if (!(con0 & (1u << x))) continue;
        uint32_t pp = r16i(c, 0xF038 + 2 * x), period = (pp + 1) * ((con1 >> (4 + x)) & 1 ? 2 : 1);
        uint32_t n = cnt(c, 12 + x, states, (con0 >> (4 + x)) & 1 ? 64 : 1);
        if (!n) continue;
        uint32_t pos = c->pwmm_pos[x] + n;
        if (pos >= period) {
            pos %= period;
            con0 |= (uint16_t)(1u << (12 + x));
            if (con0 & (1u << (8 + x))) set_ir(c, 0xF17E);
        }
        c->pwmm_pos[x] = pos;
        w16i(c, 0xF030 + 2 * x, (uint16_t)(pos <= pp ? pos : 2 * (pp + 1) - 1 - pos));
    }
    w16i(c, 0xFF30, con0);
}

static void tick(Cpu *c, uint32_t states) {
    static const struct { uint16_t tmr, rel, con; int sh; uint16_t ic; int key; } CT[4] = {
        {0xFE50, 0xFE54, 0xFF50, 0, 0xFF9C, 0}, {0xFE52, 0xFE56, 0xFF50, 8, 0xFF9E, 1},
        {0xF050, 0xF054, 0xFF20, 0, 0xF17A, 2}, {0xF052, 0xF056, 0xFF20, 8, 0xF17C, 3}};
    for (int k = 0; k < 4; k++) {
        uint32_t cc = r16i(c, CT[k].con) >> CT[k].sh;
        if (!(cc & 0x40) || (cc & 0x08)) continue;
        uint32_t n = cnt(c, CT[k].key, states, 8u << (cc & 7));
        if (!n) continue;
        uint32_t old = r16i(c, CT[k].tmr), nw = old + n;
        if (nw > 0xFFFF) {
            uint32_t rl = r16i(c, CT[k].rel), span = 0x10000 - rl;
            nw = span ? rl + (nw - 0x10000) % span : rl;
            set_ir(c, CT[k].ic);
        }
        w16i(c, CT[k].tmr, nw);
        capcom_compare(c, k >= 2, (k & 1), old, old + n, nw);
    }
    uint32_t c3 = r16i(c, 0xFF42);
    if ((c3 & 0x40) && ((c3 >> 3) & 7) == 0) {
        uint32_t n = cnt(c, 4, states, 8u << (c3 & 7));
        if (n) {
            int32_t old = r16i(c, 0xFE42), nw; int uf;
            if (c3 & 0x80) { nw = old - (int32_t)n; uf = nw < 0; } else { nw = old + (int32_t)n; uf = nw > 0xFFFF; }
            nw &= 0xFFFF;
            if (uf) {
                set_ir(c, 0xFF62);
                static const uint16_t TX[2] = {0xFE40, 0xFE44}, CX[2] = {0xFF40, 0xFF44}, IX[2] = {0xFF60, 0xFF64};
                for (int k = 0; k < 2; k++) {
                    uint32_t cc = r16i(c, CX[k]);
                    if (((cc >> 3) & 7) == 4) { nw = r16i(c, TX[k]); set_ir(c, IX[k]); }
                }
            }
            w16i(c, 0xFE42, nw);
        }
    }
    {
        static const uint16_t TX[2] = {0xFE40, 0xFE44}, CX[2] = {0xFF40, 0xFF44}, IX[2] = {0xFF60, 0xFF64};
        for (int k = 0; k < 2; k++) {
            uint32_t cc = r16i(c, CX[k]);
            if ((cc & 0x40) && ((cc >> 3) & 7) == 0) {
                uint32_t n = cnt(c, 5 + k, states, 8u << (cc & 7));
                if (n) {
                    int32_t old = r16i(c, TX[k]);
                    int32_t nw = (cc & 0x80) ? old - (int32_t)n : old + (int32_t)n;
                    if (nw < 0 || nw > 0xFFFF) set_ir(c, IX[k]);
                    w16i(c, TX[k], nw & 0xFFFF);
                }
            }
        }
    }
    uint32_t c6 = r16i(c, 0xFF48);
    if ((c6 & 0x40) && ((c6 >> 3) & 7) == 0) {
        uint32_t n = cnt(c, 7, states, 4u << (c6 & 7));
        if (n) {
            int32_t old = r16i(c, 0xFE48), nw; int of;
            if (c6 & 0x80) { nw = old - (int32_t)n; of = nw < 0; } else { nw = old + (int32_t)n; of = nw > 0xFFFF; }
            if (of) { set_ir(c, 0xFF68); if (c6 & 0x8000) nw = r16i(c, 0xFE4A); }
            w16i(c, 0xFE48, nw & 0xFFFF);
        }
    }
    uint32_t c5 = r16i(c, 0xFF46);
    if ((c5 & 0x40) && ((c5 >> 3) & 3) == 0) {
        uint32_t n = cnt(c, 8, states, 4u << (c5 & 7));
        if (n) {
            int32_t old = r16i(c, 0xFE46);
            int32_t nw = (c5 & 0x80) ? old - (int32_t)n : old + (int32_t)n;
            if (nw < 0 || nw > 0xFFFF) set_ir(c, 0xFF66);
            w16i(c, 0xFE46, nw & 0xFFFF);
        }
    }
    if (c->crank_on) crank_tick(c, states);
    pwm_tick(c, states);
    pwmmod_tick(c, states);
    if (c->adc_busy) {
        c->adc_busy -= states;
        if (c->adc_busy <= 0) { c->adc_busy = 0; adc_done(c); }
    }
}

static int pec(Cpu *c, int ch) {
    uint32_t pecc = 0xFEC0 + 2 * ch;
    uint16_t cc = r16i(c, pecc);
    int count = cc & 0xFF;
    if (count == 0) return 0;
    int bwt = cc & 0x100, inc = (cc >> 9) & 3;
    if ((c->strict & 8) && inc == 3) { inc = 2; cc = (cc & ~0x0600) | 0x0400; w16i(c, pecc, cc); }   /* UM: 11b changed to 10b */
    uint16_t src = r16i(c, 0xFCE0 + 4 * ch), dst = r16i(c, 0xFCE2 + 4 * ch);
    int stp;
    if (bwt) { pw8(c, dst, pr8(c, src)); stp = 1; } else { pw16(c, dst, pr16(c, src)); stp = 2; }
    if (inc == 1) w16i(c, 0xFCE2 + 4 * ch, dst + stp);
    else if (inc == 2) w16i(c, 0xFCE0 + 4 * ch, src + stp);
    if (count != 0xFF) {
        count--;
        w16i(c, pecc, (cc & 0xFF00) | count);
        if (count == 0) {
            if (c->strict & 8) return 2;       /* UM table 5-5: request flag stays set -> normal interrupt next arbitration */
            return 0;
        }
    }
    return 1;
}

static void service(Cpu *c) {
    if (c->idle) {                              /* IDLE ends on any interrupt request (UM 20.1) */
        for (int i = 0; i < NIC; i++) if ((c->iram[IC_ADDR[i]] & 0xC0) == 0xC0) { c->idle = 0; break; }
    }
    if (c->ext_count) return;
    uint16_t p = psw(c);
    if (!(p & F_IEN)) return;
    int cur = p >> 12, best = -1, bkey = -1;
    for (int i = 0; i < NIC; i++) {
        uint8_t b = c->iram[IC_ADDR[i]];
        if ((b & 0xC0) == 0xC0) {
            int il = (b >> 2) & 0xF;
            if (il > cur && il) {
                int key = il * 4 + (b & 3);
                if (best < 0 || key > bkey) { best = i; bkey = key; }
            }
        }
    }
    if (best < 0) return;
    int il = bkey >> 2, gl = bkey & 3;
    c->iram[IC_ADDR[best]] &= 0x7F;
    if (il >= 14) {
        int ch = (il == 15 ? 4 : 0) + gl;
        int pr = pec(c, ch);
        if (pr == 2) { c->iram[IC_ADDR[best]] |= 0x80; return; }
        if (pr) return;
    }
    c->int_stats[IC_V[best]]++;
    raise_trap(c, IC_V[best], il);
}

/* --------------------------------------------------------------- API */
/* C167 software reset: SFRs and ESFRs back to their reset values (0 here, plus the values
   cpu_new sets), IP = CSP = 0. Internal RAM (0xF200-0xFDFF) and XRAM / external RAM keep
   their contents, as on the chip; both CAN controllers go back to INIT (CSR bit 0). */
static void reset_regs(Cpu *c) {
    w16i(c, DPP0, 0); w16i(c, DPP0 + 2, 1); w16i(c, DPP0 + 4, 2); w16i(c, DPP0 + 6, 3);
    w16i(c, CSPR, 0); w16i(c, CPR, 0xFC00); w16i(c, SPR, 0xFC00);
    w16i(c, STKOV, 0xFA00); w16i(c, STKUN, 0xFC00);
    w16i(c, ONES, 0xFFFF);
    if (g_irom_on == 1) w16i(c, 0xFF12, r16i(c, 0xFF12) | 0x0400);   /* EA high: ROMEN (2 = ROM present, EA low) */
}
static void soft_reset(Cpu *c) {
    memset(c->iram + 0xF000, 0, 0x200);
    memset(c->iram + 0xFE00, 0, 0x200);
    reset_regs(c);
    c->iram[0xEF00] |= 1; c->iram[0xEE00] |= 1;
    c->ip = 0; c->einit = 0;
    c->ext_loaded = 0; c->ext_count = 0; c->ext_kind = 0; c->ext_esfr = 0;
}
EXPORT void cpu_soft_reset(Cpu *c) { soft_reset(c); }
EXPORT void cpu_wdt_stats(Cpu *c, uint64_t *out, int clear) { out[0] = c->wdt_maxgap; out[1] = c->wdt_count; out[2] = c->wdt_last; if (clear) c->wdt_maxgap = 0; }
EXPORT int cpu_step1(Cpu *c) { g = c; return step(c); }   /* one instruction, no peripheral tick (lockstep tests) */
EXPORT void cpu_set_ip(Cpu *c, uint32_t ip) { c->ip = ip & 0xFFFF; }
EXPORT int cpu_ext_pending(Cpu *c) { return c->ext_count; }
EXPORT void cpu_set_strict(Cpu *c, int mask) { c->strict = mask; }
/* an external edge on a port pin that is also a CAPCOM input (e.g. ME7.5 monitoring-module reply on P2.5 / CC5) */
EXPORT void cpu_pin_edge(Cpu *c, int port, int bits, int high, uint32_t cc_mask) { set_pin(c, port % 6, bits, high); capture(c, cc_mask, !high); }
EXPORT int cpu_idle(Cpu *c) { return c->idle; }
EXPORT uint32_t cpu_flog(int i, int f) { return g_flog[i & 63][f]; }
EXPORT uint32_t cpu_flog_n(void) { return g_fln; }
EXPORT int cpu_fl_mode(Cpu *c) { return c->fl_mode; }
EXPORT void cpu_set_seg0_plain(int on) { g_seg0_plain = on; }
EXPORT void cpu_set_irom(Cpu *c, const uint8_t *rom, int on) { if (rom) memcpy(g_irom, rom, 0x8000); g_irom_on = on; if (c && on == 1) w16i(c, 0xFF12, r16i(c, 0xFF12) | 0x0400); }
EXPORT void cpu_set_xram(uint32_t lo, uint32_t hi) { g_xlo = lo; g_xhi = hi > 0xE000 ? 0xE000 : hi; }   /* C167CS: 0xC000, 0xE000 (8 KB window, 6 KB RAM); live only while XPERCON.XPER11 and SYSCON.XPEN are set */
EXPORT void cpu_set_dev(uint32_t base, uint32_t size) { g_db = base; g_ds = size > 0x1000 ? 0x1000 : size; }
EXPORT uint8_t *cpu_dev(void) { return g_dev; }
EXPORT void cpu_set_map(uint32_t flash_base, uint32_t ext_base, uint32_t ext_size) { g_fb = flash_base; g_eb = ext_base; g_es = ext_size > 0x20000 ? 0x20000 : ext_size; }
EXPORT void cpu_flash_cmds(Cpu *c, int on, int dev) { c->fl_on = on; c->fl_dev = dev ? dev : 0x2258; c->fl_mode = 0; c->fl_step = 0; }
EXPORT uint32_t cpu_flash_stat(Cpu *c, int k) {
    switch (k) { case 0: return c->fl_prog; case 1: return c->fl_prog_bad; case 2: return c->fl_erase; case 3: return c->flash_writes; }
    if (k >= 100 && k < 164) return c->fl_erase_addr[k - 100];
    if (k >= 200 && k < 264) return c->fl_erase_len[k - 200];
    return 0;
}

EXPORT Cpu *cpu_new(uint8_t *flash, uint32_t size) {
    static int inited = 0;
    if (!inited) {
        init_sizes();
        for (int i = 0; i < NIC; i++) VEC_IC[IC_V[i]] = IC_ADDR[i];
        inited = 1;
    }
    Cpu *c = calloc(1, sizeof(Cpu));
    c->flash = flash;
    c->flash_size = size;
    reset_regs(c);
    for (int i = 0; i < 16; i++) c->adc_in[i] = 0x200;
    c->bp = 0xFFFFFFFFu;
    c->spi = STATES_PER_INSN;
    return c;
}
EXPORT void cpu_free(Cpu *c) { free(c->prof); free(c); }
EXPORT void cpu_set_callbacks(Cpu *c, rd_cb_t r, wr_cb_t w) { c->rd_cb = r; c->wr_cb = w; }
EXPORT void cpu_hook(Cpu *c, uint32_t a, int rd, int wr) {
    if (a < 0xF000 || a > 0xFFFF) return;
    c->hook_r[(a - 0xF000) >> 1] = rd;
    c->hook_w[(a - 0xF000) >> 1] = wr;
}
EXPORT void cpu_profile(Cpu *c, int on) {
    if (on && !c->prof) c->prof = calloc(0x80000, sizeof(uint32_t));
    if (!on && c->prof) { free(c->prof); c->prof = 0; }
}
EXPORT uint8_t *cpu_iram(Cpu *c) { return c->iram; }
EXPORT uint8_t *cpu_ext(Cpu *c) { return c->ext; }
EXPORT uint32_t *cpu_prof(Cpu *c) { return c->prof; }
EXPORT Cpu *cpu_struct(Cpu *c) { return c; }

EXPORT uint32_t cpu_read8(Cpu *c, uint32_t a) { return pr8(c, a); }
EXPORT uint32_t cpu_read16(Cpu *c, uint32_t a) { return pr16(c, a); }
/* host writes (the car's sensor values) are left out of the write map */
EXPORT void cpu_write8(Cpu *c, uint32_t a, uint32_t v) { int o = g_won; g_won = 0; pw8(c, a, v); g_won = o; }
EXPORT void cpu_write16(Cpu *c, uint32_t a, uint32_t v) { int o = g_won; g_won = 0; pw16(c, a, v); g_won = o; }
EXPORT uint32_t cpu_get_ip(Cpu *c) { return c->ip; }
EXPORT uint64_t cpu_icount(Cpu *c) { return c->icount; }
EXPORT uint64_t cpu_states(Cpu *c) { return c->states; }

/* run n instructions in chunks of CHUNK, ticking peripherals like emu.Emu.run */
EXPORT int cpu_run(Cpu *c, uint64_t n) {
    uint64_t done = 0;
    c->status = 0;
    g = c;
    while (done < n) {
        for (int i = 0; i < CHUNK && !c->idle; i++) {
            if (((uint32_t)c->iram[CSPR] << 16 | c->ip) == c->bp) { c->status = 3; return 3; }
            int s = step(c);
            if (s) return s;
        }
        done += CHUNK;
        c->states += CHUNK * c->spi;
        tick(c, CHUNK * c->spi);
        for (int k = 0; k < c->nforce; k++) {
            uint32_t a = c->force_addr[k];
            uint16_t v = pr16(c, a);
            uint16_t nv = (v & c->force_and[k]) | c->force_or[k];
            if (nv != v) { int ow = g_won; g_won = 0; pw16(c, a, nv); g_won = ow; }
        }
        service(c);
    }
    return 0;
}

EXPORT void cpu_set_adc(Cpu *c, int ch, uint32_t raw) { c->adc_in[ch & 15] = raw & 0x3FF; }
EXPORT uint32_t cpu_get_adc(Cpu *c, int ch) { return c->adc_in[ch & 15]; }
EXPORT void cpu_set_ignore_srst(Cpu *c, int on) { c->ignore_srst = on; }
EXPORT uint32_t cpu_srst_count(Cpu *c) { return c->srst_count; }
EXPORT uint32_t cpu_srst_pc(Cpu *c, int i) { return c->srst_pc[i & 63]; }
EXPORT uint32_t cpu_srst_r4(Cpu *c, int i) { return c->srst_r4[i & 63]; }
EXPORT uint32_t cpu_srst_r12(Cpu *c, int i) { return c->srst_r12[i & 63]; }
EXPORT uint32_t cpu_adclog(Cpu *c, int i, int f) { return c->adclog[(c->adclog_n - 1 - i) & 255][f]; }
EXPORT uint32_t cpu_adclog_n(Cpu *c) { return c->adclog_n; }
EXPORT void cpu_set_adwr(Cpu *c, int on) { c->adwr_off = !on; }
EXPORT uint32_t cpu_srst_ret(Cpu *c, int i) { return c->srst_ret[i & 63]; }
EXPORT uint32_t *cpu_int_stats(Cpu *c) { return c->int_stats; }
EXPORT uint32_t cpu_status_pc(Cpu *c) { return c->status_pc; }
EXPORT void cpu_set_bp(Cpu *c, uint32_t a) { c->bp = a; }
EXPORT void cpu_set_spi(Cpu *c, int n) { if (n >= 1 && n <= 16) c->spi = n; }
EXPORT uint32_t cpu_last_pc(Cpu *c, int i) { return c->last_pc[(c->last_i - 1 - i) & 63]; }

EXPORT void cpu_native_ports(Cpu *c, int on) { c->native_ports = on; }
EXPORT void cpu_set_pin_in(Cpu *c, int port, uint32_t v) { c->pin_in[port % 6] = v; }
EXPORT uint32_t cpu_get_pin_in(Cpu *c, int port) { return c->pin_in[port % 6]; }
EXPORT void cpu_crank(Cpu *c, int on, double period_states, int teeth, int missing,
                      uint32_t cc_mask, int port, int bits) {
    c->crank_on = on; c->crank_period = period_states; c->crank_teeth = teeth;
    c->crank_missing = missing; c->crank_cc_mask = cc_mask; c->crank_port = port; c->crank_bits = bits;
    if (on) set_pin(c, port, bits, 1);
}
EXPORT void cpu_crank_period(Cpu *c, double period_states) { c->crank_period = period_states; }
/* misfire generator (see crank_tick): ncyl segments over 2 revs, probability per segment,
   amplitude (fractional tooth-period stretch at mid-segment), offset of segment 0 in slots.
   ncyl 0 = off. Counts of generated misfires per segment: cpu_crank_misfires. */
EXPORT void cpu_crank_misfire(Cpu *c, int ncyl, const double *prob, double amp, int offset) {
    if (ncyl > 8) ncyl = 8;
    c->mf_ncyl = ncyl; c->mf_amp = amp; c->mf_off = offset; c->mf_on_seg = -1;
    if (!c->mf_rng) c->mf_rng = 12345u;
    for (int k = 0; k < 8; k++) c->mf_prob[k] = k < ncyl ? prob[k] : 0.0;
    if (ncyl <= 0) c->crank_mult = 1.0;
}
EXPORT uint32_t cpu_crank_misfires(Cpu *c, int seg) { return seg >= 0 && seg < 8 ? c->mf_count[seg] : 0; }
EXPORT void cpu_cam(Cpu *c, int on, int slot_on, int slot_off, uint32_t cc_mask, int port, int bits) {
    c->cam_on = on; c->cam_slot_on = slot_on; c->cam_slot_off = slot_off;
    c->cam_cc_mask = cc_mask; c->cam_port = port; c->cam_bits = bits;
}
/* angle cam i (0/1): n windows [a_k, b_k) in crank degrees over 720, shift in degrees */
EXPORT void cpu_cam2(Cpu *c, int i, int on, int n, const double *a, const double *b, double shift,
                     uint32_t cc_mask, int port, int bits) {
    if (i < 0 || i > 1) return;
    if (n > 8) n = 8;
    c->cam2_on[i] = on; c->cam2_n[i] = n; c->cam2_shift[i] = shift;
    for (int k = 0; k < n; k++) { c->cam2_a[i][k] = a[k]; c->cam2_b[i][k] = b[k]; }
    c->cam2_mask[i] = cc_mask; c->cam2_port[i] = port; c->cam2_bits[i] = bits;
    if (on) c->cam_on = 0;          /* replaces the slot cam */
}
EXPORT void cpu_cam2_shift(Cpu *c, int i, double shift) { if (i >= 0 && i < 2) c->cam2_shift[i] = shift; }
EXPORT uint64_t cpu_crank_edges(Cpu *c) { return c->crank_edges; }
/* PWM generator k (0..3): period in CPU states, duty 0..1 (high time), on a capture pin */
EXPORT void cpu_pwm(Cpu *c, int k, int on, double period, double duty, uint32_t cc_mask, int port, int bits) {
    if (k < 0 || k > 3) return;
    if (duty < 0.001) duty = 0.001;
    if (duty > 0.999) duty = 0.999;
    c->pwm_on[k] = on; c->pwm_period[k] = period; c->pwm_duty[k] = duty;
    c->pwm_cc_mask[k] = cc_mask; c->pwm_port[k] = port; c->pwm_bits[k] = bits;
}

/* PWM generator k as a repeating pulse train: n (period, duty) pairs, one per period. Set up
   the generator with cpu_pwm first (pin, capture channels); n = 0 returns to plain PWM. */
EXPORT void cpu_pwm_seq(Cpu *c, int k, int n, const double *period, const double *duty) {
    if (k < 0 || k > 3) return;
    if (n > 8) n = 8;
    if (n < 0) n = 0;
    for (int i = 0; i < n; i++) {
        double d = duty[i]; if (d < 0.001) d = 0.001; if (d > 0.999) d = 0.999;
        c->pwm_seq_p[k][i] = period[i]; c->pwm_seq_d[k][i] = d;
    }
    /* same length as the running train: the new values take effect period by period, in
       step (no restart, so a frame being received is not broken) */
    if (n && n == c->pwm_seq_n[k]) return;
    c->pwm_seq_n[k] = n; c->pwm_seq_i[k] = 0;
    if (n) { c->pwm_period[k] = period[0]; c->pwm_duty[k] = c->pwm_seq_d[k][0]; }
}

EXPORT int cpu_force(Cpu *c, uint32_t addr, uint32_t and_mask, uint32_t or_mask) {
    for (int k = 0; k < c->nforce; k++)
        if (c->force_addr[k] == (addr & ~1u)) { c->force_and[k] = and_mask; c->force_or[k] = or_mask; return k; }
    if (c->nforce >= 32) return -1;
    c->force_addr[c->nforce] = addr & ~1u; c->force_and[c->nforce] = and_mask; c->force_or[c->nforce] = or_mask;
    return c->nforce++;
}
EXPORT void cpu_force_clear(Cpu *c) { c->nforce = 0; }

EXPORT void cpu_watch(Cpu *c, uint32_t lo, uint32_t hi){ g_wlo=lo; g_whi=hi; g_wn=0; }
EXPORT void cpu_rmap(Cpu *c, int on){ if (on == 2) { memset(g_rcnt, 0, sizeof g_rcnt); memset(g_rpc, 0, sizeof g_rpc); } g_ron = on != 0; }
EXPORT uint8_t *cpu_rmap_cnt(Cpu *c){ return g_rcnt; }
EXPORT void cpu_rmap_ignore(Cpu *c, uint32_t lo, uint32_t hi){ if (lo == hi) g_nign = 0; else if (g_nign < 8) { g_rign[g_nign][0] = lo; g_rign[g_nign][1] = hi; g_nign++; } }
EXPORT uint32_t *cpu_rmap_pc(Cpu *c){ return &g_rpc[0][0]; }
EXPORT uint32_t cpu_watch_n(Cpu *c){ return g_wn; }
EXPORT void cpu_wmap(Cpu *c, int on){ if (on == 2) { memset(g_wcnt, 0, sizeof g_wcnt); memset(g_wpc, 0, sizeof g_wpc); } g_won = on != 0; }
EXPORT uint8_t *cpu_wmap_cnt(Cpu *c){ return g_wcnt; }
EXPORT uint32_t *cpu_wmap_pc(Cpu *c){ return g_wpc; }
EXPORT uint32_t cpu_watch_get(Cpu *c, uint32_t i, int f){ return g_wlog[i][f]; }
EXPORT int cpu_einit(Cpu *c) { return c->einit; }
