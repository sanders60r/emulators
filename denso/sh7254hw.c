/* sh7254hw.c: the SH72543R peripherals and the run loop in C, a line-for-line port of the clocked
 * models in sh7254.py, atu3.py and periph.py's HCAN / Board.port (INTC, CMT, WDT, RCAN-TL1, ATU-III
 * timers A-G, RSPI, DMAC, ADC, I/O ports, crank / cam wheel). The Python models stay the reference:
 * DENSO_HW=py (or sh7254.Chip(..., hw=False)) runs them, and hw_compare.py compares the two.
 *
 * Included at the end of sh2acore.c. Every model field is an s64 (Python's integers, for the range
 * they have here), a double or a byte, listed once in HW_FIELDS; Python reads the list through
 * sh_hw_field() and puts the fields behind the models' own attribute names (sh7254c.py), so there
 * is no second copy of the layout.
 *
 * What stays in Python, reached by callbacks: the flash controller's registers and data flash
 * (rd_fn / wr_fn), and by ev(): the RSPI devices, timed pin changes, plant models, counters of
 * unmodelled settings and DMA to addresses outside flash, RAM and the peripherals.
 */
typedef s64 I;
typedef u32 (*ev_fn)(u32 kind, u32 a, u32 b, u32 v);
enum { EV_SPI = 1, EV_TIMED, EV_PLANT, EV_TXFULL, EV_UNMOD, EV_MEMRD, EV_MEMWR };
enum { UM_DMA_RS8 = 1, UM_DMA_FLOAT, UM_ADC_EXT, UM_ADC_INT };

#define NONE_ INT64_MIN              /* Python's None in busy / inflight / tx / ev_t / next */
#define NVEC 512
#define NEV 4096                     /* wheel edges */
#define NRX 1024                     /* CAN queues, frames */
#define NTX 4096
#define IOBASE 0xFFF00000u
#define NIO 0x100008
#define PCLK_HZ 40000000.0
#define F_COUNTS 1.024e9             /* atu3.TimerF.COUNTS_PER_S */

/* X(name, dims) s64; D double; B bytes */
#define HW_FIELDS(X, D, B) \
  X(intc_ipr,[30]) X(intc_sintr,[16]) X(intc_icr0,) X(intc_icr1,) X(intc_irqrr,) X(taken,[NVEC]) X(vec_ipr,[NVEC][2]) \
  X(cmt_cmstr,) X(cmt_cmcr,[2]) X(cmt_cmsr,[2]) X(cmt_cnt,[2]) X(cmt_cor,[2]) X(cmt_frac,[2]) X(cmt_matches,[2]) X(cmt_cmsr_read,[2]) \
  X(wdt_v,[4]) X(wdtw,[4]) \
  X(atu_enr,) X(atu_pscr,[4]) X(atu_tcra,) X(atu_a_base,) X(atu_a_t0,) \
  X(atua_tior1,) X(atua_tior2,) X(atua_tsr,) X(atua_tier,) X(atua_read1,) X(atua_icr,[6]) X(atua_captures,[6]) \
  X(atub_tcr,) X(atub_tior,) X(atub_tsr,) X(atub_tier,) X(atub_read1,) X(atub_b0_base,) X(atub_b0_t0,) X(atub_b0_cmp,) \
  X(atub_icrb0,) X(atub_ocrb0,) X(atub_tcntb1,) X(atub_ocrb1,) X(atub_icrb1,) X(atub_icrb2,) X(atub_ldb,) X(atub_rldb,) \
  X(atub_tcntb2,) X(atub_pim,) X(atub_ev_t,) X(atub_ev_int,) X(atub_b6_base,) X(atub_b6_t0,) X(atub_ocrb6,) X(atub_ocrb7,) \
  X(atub_b6_cmp,) X(atub_b3,) X(atub_b4_base,) X(atub_b4_t0,) X(atub_b5,) X(atub_cclr,) X(atub_agckm,) X(atub_events,) \
  X(atuc_tstr,) X(atuc_tcr,[5]) X(atuc_tier,[5]) X(atuc_tior,[5]) X(atuc_tsr,[5]) X(atuc_read1,[5]) X(atuc_gr,[5][4]) \
  X(atuc_base,[5]) X(atuc_t0,[5]) X(atuc_seen,[5]) X(cmatch,[5][4]) X(ccap,[5][4]) \
  X(atud_tstr,) X(atud_tcr,[4]) X(atud_base,[4][2]) X(atud_t0,[4][2]) \
  X(atue_tstre,) X(atue_tcr,[6]) X(atue_tier,[6]) X(atue_rld,[6]) X(atue_tsr,[6]) X(atue_psc,[6]) X(atue_sstr,[6]) \
  X(atue_cyl,[6][4]) X(atue_dtr,[6][4]) X(atue_crld,[6][4]) X(atue_drld,[6][4]) X(atue_cnt,[6][4]) X(atue_frac,[6]) \
  X(atue_read1,[6]) X(atue_matches,) \
  X(atuf_tstr,) X(atuf_tcr,[20]) X(atuf_tier,[20]) X(atuf_tsr,[20]) X(atuf_period,[20]) X(atuf_high,[20]) X(atuf_captures,[20]) \
  X(pwm_on,[20]) D(pwm_hz,[20]) D(pwm_duty,[20]) X(fnext_on,[20]) D(fnext,[20]) \
  X(atug_tstr,) X(atug_tcr,[6]) X(atug_tsr,[6]) X(atug_cnt,[6]) X(atug_ocr,[6]) X(atug_frac,[6]) X(atug_read1,[6]) X(atug_matches,[6]) \
  X(rspi_spsr,[3]) X(rspi_read1,[3]) X(rspi_rx,[3]) X(rspi_tx,[3]) X(rdone_t,[3]) X(rdone_v,[3]) X(rkeep,[3][17]) \
  X(dmac_sar,[8]) X(dmac_dar,[8]) X(dmac_tcr,[8]) X(dmac_chcr,[8]) X(dmac_chfr,[8]) X(dmac_temsk,[8]) X(dmac_rsar,[8]) \
  X(dmac_rdar,[8]) X(dmac_rtcr,[8]) X(dmac_arcr,[8]) X(dmac_rarcr,[8]) X(dmac_read1,[8]) X(dmac_dmaor,) X(dmac_dmafr,) X(dmac_done,[8]) \
  X(adc_csr,[2]) X(adc_ref,[2]) X(adc_read1,[2]) X(adc_cer,[2]) X(adc_ans,[2]) X(adc_adr,[2][29]) X(adc_busy,[2]) X(adc_scans,[2]) \
  X(akeep,[2][7]) X(analog,[64]) \
  X(pins,[11]) X(seen_pin,[11][16][2]) X(timed_next,) X(board_now,) \
  X(rcan_mcr,[2]) X(rcan_irr,[2]) X(rcan_imr,[2]) X(rcan_txpr,[2]) X(rcan_txack,[2]) X(rcan_aback,[2]) X(rcan_rxpr,[2]) \
  X(rcan_rfpr,[2]) X(rcan_mbimr,[2]) X(rcan_umsr,[2]) X(rcan_busy,[2]) X(rcan_dropped,[2]) B(rcan_mem,[2][0x800]) \
  X(cinfl,[2]) X(cin,[2][3]) B(cin_d,[2][8]) \
  X(crx,[2][NRX][3]) B(crx_d,[2][NRX][8]) X(crx_h,[2]) X(crx_t,[2]) \
  X(ctx,[2][NTX][3]) B(ctx_d,[2][NTX][8]) X(ctx_n,[2]) \
  D(wheel_rpm,) D(wheel_deg,) X(wheel_t,) X(wheel_i,) X(wn,) D(wang,[NEV]) X(wsig,[NEV]) X(wrise,[NEV]) X(wseen,[64]) X(wroute,[64]) \
  X(plant_left,) X(plant_pend,) X(slices,) \
  B(io,[NIO]) B(io_set,[NIO])

struct LogE { u32 pc, a, sd, first; u64 n; };       /* bus.log / bus.first; sd: size | 0x100 write */
struct HW {
#define X(n, d) I n d;
#define D(n, d) double n d;
#define B(n, d) u8 n d;
    HW_FIELDS(X, D, B)
#undef X
#undef D
#undef B
    ev_fn ev;
};
typedef struct HW HW;
#define H (c->hw)

static inline I floordiv(I a, I b) { I q = a / b; return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q; }
#define U32(x) ((I)(u32)(x))
#define M20 0xFFFFFLL
#define M24 0xFFFFFFLL
static inline I imin(I a, I b) { return a < b ? a : b; }
static inline I imax(I a, I b) { return a > b ? a : b; }

/* ------------------------------------------------------------------ ATU: clock lines, TCNTA */
static inline I now_(CPU *c) { return (I)(c->s.icount >> 2); }      /* icount * PCLK // ICLK */
static I tcnta_at(HW *h, I t) {
    if ((h->atu_enr & 3) != 3 || (h->atu_tcra & 7) >= 4) return h->atu_a_base;
    return U32(h->atu_a_base + floordiv(t - h->atu_a_t0, h->atu_pscr[h->atu_tcra & 7] + 1));
}
static void atu_freeze(CPU *c) { H->atu_a_base = tcnta_at(H, now_(c)); H->atu_a_t0 = now_(c); }

/* ------------------------------------------------------------------ timer B */
static inline int b_on(HW *h) { return (h->atu_enr & 6) == 6; }
static I tcntb0(HW *h, I t) {
    if (!b_on(h)) return h->atub_b0_base;
    return U32(h->atub_b0_base + floordiv(t - h->atub_b0_t0, h->atu_pscr[h->atub_tcr & 3] + 1));
}
static inline I agck1(HW *h, I t) {
    if (!b_on(h) || h->atub_ev_t == NONE_ || !h->atub_ev_int) return 0;
    return floordiv((t - h->atub_ev_t) * h->atub_pim, h->atub_ev_int);
}
static I b6_at(HW *h, I t) {
    I e = h->atub_ev_t == NONE_ ? 0 : h->atub_ev_t;
    return h->atub_b6_t0 >= e ? (h->atub_b6_base + agck1(h, t) - agck1(h, h->atub_b6_t0)) & M20 : h->atub_b6_base;
}
static I b4_at(HW *h, I t) {
    I v = h->atub_b4_base + agck1(h, t) - agck1(h, h->atub_b4_t0);
    if (h->atub_tior & 8 && h->atub_b4_base <= h->atub_b3) v = imin(v, h->atub_b3);
    return v & M20;
}
static I b5_at(HW *h, I t) {
    if (h->atub_tior & 0x40 || !h->atub_cclr) return h->atub_b5;
    return imax(h->atub_b5, imin(b4_at(h, t), h->atub_cclr));
}
static inline I agckm_at(HW *h, I t) { return h->atub_agckm + imax(0, b5_at(h, t) - h->atub_b5); }
static void b_settle(HW *h, I t) {
    I n = b5_at(h, t);
    if (n > h->atub_b5) { h->atub_agckm += n - h->atub_b5; h->atub_b5 = n; }
}
static void b_event(HW *h, I t) {
    I v;
    if (!b_on(h) || !(h->atub_tior & 0x20)) return;
    h->atub_events++;
    b_settle(h, t);
    v = tcntb0(h, t);
    h->atub_icrb0 = v; h->atub_tsr |= 2; h->atub_b0_base = 1; h->atub_b0_t0 = t; h->atub_b0_cmp = 0;
    h->atub_icrb1 = U32(h->atub_icrb1 + v);
    h->atub_tcntb1 = (h->atub_tcntb1 + 1) & 0xFF;
    if (h->atub_tcntb1 == h->atub_ocrb1) { h->atub_tsr |= 4; h->atub_icrb2 = h->atub_icrb1; h->atub_icrb1 = 0; }
    if (!(h->atub_tior & 0x10)) {
        I src = h->atub_tior & 0x80 ? h->atub_ldb : h->atub_icrb0 & 0xFFFFFF;
        h->atub_tcntb2 = U32(src << 8); h->atub_rldb = ((src - h->atub_pim) * 256) & 0xFFFFFF00LL;
    }
    if (h->atub_ev_t != NONE_) h->atub_ev_int = t - h->atub_ev_t;
    h->atub_ev_t = t;
    h->atub_b6_base = 0; h->atub_b6_t0 = t; h->atub_b6_cmp = 0;
    if (h->atub_b3 == 0) {
        if (h->atub_cclr && !(h->atub_tior & 0x40) && h->atub_b5 < h->atub_cclr) h->atub_agckm += h->atub_cclr - h->atub_b5;
        h->atub_b4_base = 0; h->atub_b5 = 1;
    } else h->atub_b4_base = h->atub_b3;
    h->atub_b4_t0 = t;
    h->atub_b3 = (h->atub_b3 + h->atub_pim) & M20;
}
static void b_tick(HW *h, I t) {
    b_settle(h, t);
    if (!h->atub_b0_cmp && b_on(h) && tcntb0(h, t) >= h->atub_ocrb0) { h->atub_tsr |= 1; h->atub_b0_cmp = 1; }
    if (!h->atub_b6_cmp && h->atub_tior & 1 && b6_at(h, t) >= h->atub_ocrb6 && h->atub_ev_t != NONE_) { h->atub_tsr |= 8; h->atub_b6_cmp = 1; }
}

/* ------------------------------------------------------------------ timer A captures, the wheel */
static void a_edge(HW *h, I n, int rising, I t) {
    I io = h->atua_tior1 >> (2 * n) & 3, sel;
    if (!((rising && io & 1) || (!rising && io & 2))) return;
    h->atua_icr[n] = tcnta_at(h, t); h->atua_tsr |= 1LL << n; h->atua_captures[n]++;
    sel = h->atu_tcra >> 3 & 7;
    if ((sel == 1 && n == 0) || (sel == 2 && n == 1) || (sel == 4 && n == 2)) b_event(h, t);
}
static inline double w_ahead(HW *h) {
    double a = h->wang[h->wheel_i] - h->wheel_deg;
    return a < -1e-6 ? a + 720.0 : (0.0 > a ? 0.0 : a);
}
static I w_until(HW *h, I now) {
    double d = h->wheel_rpm * 6.0 / PCLK_HZ;
    if (d <= 0 || !h->wn) return NONE_;
    return imax(1, (I)(w_ahead(h) / d) + 1 - (now - h->wheel_t));
}
static void w_advance(HW *h, I now) {
    double d = h->wheel_rpm * 6.0 / PCLK_HZ, t = (double)h->wheel_t;
    if (d <= 0 || !h->wn) { h->wheel_t = now; return; }
    for (;;) {
        double te = t + w_ahead(h) / d; I i = h->wheel_i, sig;
        if (te > (double)now) break;
        h->wheel_deg = h->wang[i]; t = te; h->wheel_i = (i + 1) % h->wn;
        sig = h->wsig[i]; h->wseen[sig]++;
        if (h->wroute[sig] >= 0) a_edge(h, h->wroute[sig], (int)h->wrise[i], (I)te);
    }
    h->wheel_deg = fmod(h->wheel_deg + ((double)now - t) * d, 720.0); h->wheel_t = now;
}

/* ------------------------------------------------------------------ timers C and D */
static I line_ticks(HW *h, I line, I t0, I t1) {
    if (t1 <= t0) return 0;
    if (line < 4) {
        I d = h->atu_pscr[line] + 1;
        if (!(h->atu_enr >> 1 & 1)) return 0;
        return t1 / d - t0 / d;
    }
    if (line == 5) return agckm_at(h, t1) - agckm_at(h, t0);
    return 0;
}
static inline int c_run(HW *h, int n) { return (int)(h->atuc_tstr >> n & 1 & (h->atu_enr >> 3)); }
static I c_cnt(HW *h, int n, I t) {
    if (!c_run(h, n)) return h->atuc_base[n];
    return (h->atuc_base[n] + line_ticks(h, h->atuc_tcr[n] & 7, h->atuc_t0[n], t)) & M24;
}
static void c_check(HW *h, int n, I t) {
    I old, new_, inc; int m;
    if (!c_run(h, n)) return;
    old = h->atuc_seen[n]; new_ = c_cnt(h, n, t);
    if (new_ == old) return;
    inc = (new_ - old) & M24;
    for (m = 0; m < 4; m++) {
        I io = h->atuc_tior[n] >> (4 * m) & 7;
        if (io < 1 || io > 3) continue;
        if (((h->atuc_gr[n][m] - old - 1) & M24) < inc) {
            h->atuc_tsr[n] |= 1LL << m; h->cmatch[n][m]++;
            if (m == 0 && h->atuc_tcr[n] & 8) {
                I rest = (new_ - h->atuc_gr[n][0]) & M24;
                h->atuc_base[n] = rest; h->atuc_t0[n] = t; new_ = rest;
            }
        }
    }
    if (old + inc > M24) h->atuc_tsr[n] |= 0x10;
    h->atuc_seen[n] = new_;
}
static void c_freeze(CPU *c, int n) {
    I t = now_(c);
    c_check(H, n, t); H->atuc_base[n] = c_cnt(H, n, t); H->atuc_t0[n] = t; H->atuc_seen[n] = H->atuc_base[n];
}
static I c_until(HW *h, int n, I now) {
    I k, d, best = NONE_; int m;
    if (!c_run(h, n) || (h->atuc_tcr[n] & 7) > 3) return NONE_;
    k = c_cnt(h, n, now); d = h->atu_pscr[h->atuc_tcr[n] & 7] + 1;
    for (m = 0; m < 4; m++) {
        I io = h->atuc_tior[n] >> (4 * m) & 7, left;
        if (io < 1 || io > 3) continue;
        left = (h->atuc_gr[n][m] - k) & M24; if (!left) left = 0x1000000;
        best = best == NONE_ ? left : imin(best, left);
    }
    return best == NONE_ ? NONE_ : best * d;
}
static I d_cnt(HW *h, int n, int k, I t) {
    if (!(h->atud_tstr >> n & 1 & (h->atu_enr >> 4))) return h->atud_base[n][k];
    return U32(h->atud_base[n][k] + line_ticks(h, h->atud_tcr[n] >> (k == 0 ? 4 : 8) & 7, h->atud_t0[n][k], t));
}
static void d_freeze(CPU *c) {
    I t = now_(c); int n, k;
    for (n = 0; n < 4; n++) for (k = 0; k < 2; k++) { H->atud_base[n][k] = d_cnt(H, n, k, t); H->atud_t0[n][k] = t; }
}

/* ------------------------------------------------------------------ timers E, F, G, CMT */
static void e_tick(HW *h, I pclk) {
    int n, m;
    if (!(h->atu_enr >> 5 & 1 && h->atu_enr >> 1 & 1)) return;
    for (n = 0; n < 6; n++) {
        I d, steps;
        if (!h->atue_sstr[n] || !(h->atue_tstre >> n & 1) || h->atue_tcr[n] > 3) continue;
        d = (h->atu_pscr[h->atue_tcr[n]] + 1) * (h->atue_psc[n] + 1);
        h->atue_frac[n] += pclk;
        if (h->atue_frac[n] < d) continue;
        steps = h->atue_frac[n] / d; h->atue_frac[n] %= d;
        for (m = 0; m < 4; m++) {
            I k, cy;
            if (!(h->atue_sstr[n] >> m & 1)) continue;
            k = h->atue_cnt[n][m]; cy = h->atue_cyl[n][m];
            if (cy && k <= cy) {
                I left = cy - k;
                if (steps >= left) {
                    I rest = (steps - left) % cy;
                    h->atue_cnt[n][m] = 1 + rest;                 /* rest < cy always */
                    h->atue_tsr[n] |= 1LL << m; h->atue_matches++;
                } else h->atue_cnt[n][m] = k + steps;
            } else {
                I v = k + steps;
                if (v > 0xFFFF) h->atue_tsr[n] |= 0x10LL << m;
                h->atue_cnt[n][m] = v & 0xFFFF;
            }
        }
    }
}
static void f_tick(HW *h, I now) {
    int n;
    for (n = 0; n < 20; n++) {
        double per, t, du;
        if (!h->pwm_on[n]) continue;
        if (h->pwm_hz[n] <= 0) { h->fnext_on[n] = 0; continue; }
        per = PCLK_HZ / h->pwm_hz[n];
        if (!h->fnext_on[n]) { h->fnext_on[n] = 1; h->fnext[n] = (double)now + per; continue; }
        t = h->fnext[n];
        while (t <= (double)now) {
            if (h->atuf_tstr >> n & 1 && (h->atuf_tcr[n] >> 2 & 7) == 4) {
                double k = F_COUNTS / PCLK_HZ;
                du = h->pwm_duty[n]; du = du < 1.0 ? du : 1.0; du = du > 0.0 ? du : 0.0;
                h->atuf_period[n] = U32((I)(per * k)); h->atuf_high[n] = U32((I)(per * du * k));
                h->atuf_tsr[n] |= 1; h->atuf_captures[n]++;
            }
            t += per;
        }
        h->fnext[n] = t;
    }
}
static void adc_trigger(HW *h, int u);
static inline I g_period(HW *h, int n) {
    I line = h->atug_tcr[n] >> 4 & 7;
    if (!(h->atu_enr >> 7 & 1 && h->atu_enr >> 1 & 1 && h->atug_tstr >> n & 1) || line > 3) return NONE_;
    return h->atu_pscr[line] + 1;
}
static inline I g_left(HW *h, int n) { I l = (h->atug_ocr[n] - h->atug_cnt[n]) & 0xFFFF; return l ? l : 0x10000; }
static void g_tick(HW *h, I pclk) {
    int n;
    for (n = 0; n < 6; n++) {
        I d = g_period(h, n), steps;
        if (d == NONE_) continue;
        h->atug_frac[n] += pclk; steps = h->atug_frac[n] / d; h->atug_frac[n] %= d;
        while (steps) {
            I left = g_left(h, n);
            if (steps >= left) {
                steps -= left; h->atug_cnt[n] = 0; h->atug_tsr[n] |= 1; h->atug_matches[n]++;
                if (n >= 4) adc_trigger(h, n - 4);
            } else { h->atug_cnt[n] += steps; steps = 0; }
        }
    }
}
static const I CMT_DIV[4] = {8, 32, 128, 512};
static void cmt_tick(HW *h, I pclk) {
    int k;
    for (k = 0; k < 2; k++) {
        I d, steps;
        if (!(h->cmt_cmstr >> k & 1)) continue;
        d = CMT_DIV[h->cmt_cmcr[k] & 3];
        h->cmt_frac[k] += pclk; steps = h->cmt_frac[k] / d; h->cmt_frac[k] %= d;
        while (steps) {
            I left = ((h->cmt_cor[k] - h->cmt_cnt[k]) & 0xFFFF) + 1;
            if (steps >= left) { steps -= left; h->cmt_cnt[k] = 0; h->cmt_cmsr[k] = 1; h->cmt_matches[k]++; }
            else { h->cmt_cnt[k] = (h->cmt_cnt[k] + steps) & 0xFFFF; steps = 0; }
        }
    }
}

/* ------------------------------------------------------------------ RCAN-TL1 (periph.HCAN, sh7254.RCAN) */
#define MB(n) (0x100 + 32 * (n))
static inline u32 mbw(HW *h, int k, int o) { return (u32)h->rcan_mem[k][o] << 8 | h->rcan_mem[k][o + 1]; }
static void can_frame(HW *h, int k, int n, u32 *id, u32 *ext, u32 *len, const u8 **d) {
    int o = MB(n); u32 w0 = mbw(h, k, o), w1 = mbw(h, k, o + 2), std = w0 >> 2 & 0x7FF, dlc = h->rcan_mem[k][o + 0x11] & 0xF;
    *ext = w0 >> 15 & 1; *id = *ext ? std << 18 | (w0 & 3) << 16 | w1 : std;
    *len = dlc < 8 ? dlc : 8; *d = h->rcan_mem[k] + o + 8;
}
static int can_accept(HW *h, int k) {
    u32 id = (u32)h->cin[k][0], ext = (u32)h->cin[k][1], len = (u32)h->cin[k][2], w0, w1, cmp0, cmp1; int n;
    if (ext) { w0 = 0x8000u | (id >> 18 & 0x7FF) << 2 | (id >> 16 & 3); w1 = id & 0xFFFF; }
    else { w0 = (id & 0x7FF) << 2; w1 = 0; }
    cmp0 = 0x1FFCu | (ext ? 3u : 0u); cmp1 = ext ? 0xFFFFu : 0u;
    for (n = 31; n >= 0; n--) {
        int o = MB(n); u32 mbc = h->rcan_mem[k][o + 0x10] & 7, m0, m1, l0, l1; I bit = 1LL << n; u8 *m = h->rcan_mem[k];
        if (mbc != 2 && mbc != 3) continue;
        m0 = mbw(h, k, o); m1 = mbw(h, k, o + 2); l0 = mbw(h, k, o + 4); l1 = mbw(h, k, o + 6);
        if ((m0 >> 15 & 1) != ext) continue;
        if (((m0 ^ w0) & cmp0 & ~l0) || ((m1 ^ w1) & cmp1 & ~l1)) continue;
        if (h->rcan_rxpr[k] & bit) { h->rcan_umsr[k] |= bit; if (m[o + 0x10] & 0x20) return 1; }
        m[o] = (u8)((m[o] & 0x40) | w0 >> 8); m[o + 1] = (u8)w0; m[o + 2] = (u8)(w1 >> 8); m[o + 3] = (u8)w1;
        m[o + 0x11] = (u8)((m[o + 0x11] & 0xF0) | len);
        memcpy(m + o + 8, h->cin_d[k], 8);
        h->rcan_rxpr[k] |= bit;
        return 1;
    }
    return 0;
}
#define CAN_RXF 99
#define FRAME_PCLK 4400
static void can_tick(HW *h, I pclk) {
    int k, n;
    for (k = 0; k < 2; k++) {
        if (h->rcan_mcr[k] & 0x23) continue;
        if (h->rcan_busy[k] > 0) {
            I f;
            h->rcan_busy[k] -= pclk;
            if (h->rcan_busy[k] > 0) continue;
            f = h->cinfl[k]; h->cinfl[k] = NONE_;
            if (f == CAN_RXF) { if (!can_accept(h, k)) h->rcan_dropped[k]++; }
            else if (f != NONE_) {
                u32 id, ext, len; const u8 *d; I bit = 1LL << f, *q; I j;
                if (h->ctx_n[k] >= NTX) h->ev(EV_TXFULL, (u32)k, 0, 0);
                can_frame(h, k, (int)f, &id, &ext, &len, &d);
                j = h->ctx_n[k]++; q = h->ctx[k][j]; q[0] = id; q[1] = ext; q[2] = len; memcpy(h->ctx_d[k][j], d, 8);
                h->rcan_txpr[k] &= ~bit; h->rcan_txack[k] |= bit;
            }
        }
        if (h->cinfl[k] == NONE_) {
            if (h->crx_h[k] != h->crx_t[k]) {
                I j = h->crx_h[k] & (NRX - 1);
                memcpy(h->cin[k], h->crx[k][j], sizeof h->cin[k]); memcpy(h->cin_d[k], h->crx_d[k][j], 8);
                h->crx_h[k]++; h->cinfl[k] = CAN_RXF; h->rcan_busy[k] = FRAME_PCLK;
            } else if (h->rcan_txpr[k]) {
                int best = -1; u64 bk = 0;
                for (n = 31; n >= 0; n--) {
                    u32 id, ext, len; const u8 *d; u64 key;
                    if (!(h->rcan_txpr[k] >> n & 1)) continue;
                    if (h->rcan_mcr[k] & 4) { best = n; break; }
                    can_frame(h, k, n, &id, &ext, &len, &d);
                    key = ext ? (u64)(id >> 18) << 19 | 1u << 18 | (id & 0x3FFFF) : (u64)id << 19;
                    if (best < 0 || key < bk) { best = n; bk = key; }           /* ties: the higher mailbox */
                }
                h->cinfl[k] = best; h->rcan_busy[k] = FRAME_PCLK;
            }
        }
    }
}
static I can_irr(HW *h, int k) {
    I mask = ~h->rcan_mbimr[k] & 0xFFFFFFFFLL, v = h->rcan_irr[k] & ~0x0306LL;
    if (h->rcan_rxpr[k] & mask) v |= 2;
    if (h->rcan_rfpr[k] & mask) v |= 4;
    if ((h->rcan_txack[k] | h->rcan_aback[k]) & mask) v |= 0x100;
    if (h->rcan_umsr[k]) v |= 0x200;
    return v;
}
static I *can_pair(HW *h, int k, u32 base) {
    switch (base) {
    case 0x20: return &h->rcan_txpr[k]; case 0x30: return &h->rcan_txack[k]; case 0x38: return &h->rcan_aback[k];
    case 0x40: return &h->rcan_rxpr[k]; case 0x48: return &h->rcan_rfpr[k]; case 0x50: return &h->rcan_mbimr[k];
    case 0x58: return &h->rcan_umsr[k];
    }
    return NULL;
}
static u32 can_reg16(HW *h, int k, u32 o) {
    switch (o) {
    case 0x00: return (u32)h->rcan_mcr[k];
    case 0x02: { I m = h->rcan_mcr[k]; return (u32)((m & 1) << 3 | (m & 0x22 ? 1 : 0) << 4 | (!h->rcan_txpr[k] ? 1 : 0) << 2); }
    case 0x08: return (u32)can_irr(h, k);
    case 0x0A: return (u32)h->rcan_imr[k];
    case 0x0C: return 0;
    }
    if (o >= 0x20 && o < 0x60 && (o & 7) < 4) {
        I *p = can_pair(h, k, o & ~7u), v = p ? *p : 0;
        return (u32)((o & 2 ? v : v >> 16) & 0xFFFF);
    }
    return mbw(h, k, (int)o);
}
static void can_put16(HW *h, int k, u32 o, u32 v) {
    switch (o) {
    case 0x00: {
        I old = h->rcan_mcr[k]; h->rcan_mcr[k] = v;
        if (v & 1 && !(old & 1)) h->rcan_irr[k] |= 1;
        if (v & 0x22 && !(old & 0x22) && !(v & 1)) h->rcan_irr[k] |= 1;
        return; }
    case 0x02: case 0x0C: return;
    case 0x08: h->rcan_irr[k] &= ~(I)(v & 0xFCF9); return;
    case 0x0A: h->rcan_imr[k] = v; return;
    }
    if (o >= 0x20 && o < 0x60 && (o & 7) < 4) {
        u32 base = o & ~7u; I bits = o & 2 ? (I)v : (I)v << 16;
        if (base == 0x20) h->rcan_txpr[k] |= bits & ~1LL;
        else if (base == 0x28) {
            I cancel = h->rcan_txpr[k] & bits & ~1LL;
            if (h->cinfl[k] != NONE_ && h->cinfl[k] != CAN_RXF) cancel &= ~(1LL << h->cinfl[k]);
            h->rcan_txpr[k] &= ~cancel; h->rcan_aback[k] |= cancel;
        } else if (base == 0x50) h->rcan_mbimr[k] = (h->rcan_mbimr[k] & (o & 2 ? 0xFFFF0000LL : 0xFFFFLL)) | bits;
        else *can_pair(h, k, base) &= ~bits;
        return;
    }
    h->rcan_mem[k][o] = (u8)(v >> 8); h->rcan_mem[k][o + 1] = (u8)v;
}
static u32 can_rd(HW *h, u32 a, int n) {
    u32 out = 0; int i;
    for (i = 0; i < n; i++) {
        u32 x = a + (u32)i - 0xFFFFD000u, o = x & 0x7FF, k = x >> 11, w;
        if (k > 1) return 0;                             /* past the model: the Python one raises, read as 0 */
        w = can_reg16(h, (int)k, o & ~1u);
        out = out << 8 | (o & 1 ? w & 0xFF : w >> 8 & 0xFF);
    }
    return out;
}
static void can_wr(HW *h, u32 a, int n, u32 v) {
    int i = 0;
    while (i < n) {
        u32 x = a + (u32)i - 0xFFFFD000u, o = x & 0x7FF, k = x >> 11, b, w;
        if (k > 1) return;
        if (!(o & 1) && i + 1 < n) { can_put16(h, (int)k, o, v >> (8 * (n - i - 2)) & 0xFFFF); i += 2; continue; }
        b = v >> (8 * (n - i - 1)) & 0xFF;
        if (o >= 0x100) h->rcan_mem[k][o] = (u8)b;
        else {
            u32 e = o & ~1u;
            w = can_reg16(h, (int)k, e);
            w = o & 1 ? (w & 0xFF00) | b : (w & 0x00FF) | b << 8;
            if (e == 8 || e == 0x30 || e == 0x38 || e == 0x40 || e == 0x48 || e == 0x58) w = o & 1 ? b : b << 8;
            can_put16(h, (int)k, e, w);
        }
        i++;
    }
}

/* ------------------------------------------------------------------ DMAC, ADC */
static u32 hw_get(CPU *c, u32 a, int n);
static void hw_put(CPU *c, u32 a, int n, u32 v);
static u32 mem_rd(CPU *c, u32 a, int n) {
    if ((u64)a + n <= FLASH_END) return be(c->flash + a, n);
    if (a >= RAM0 && (u64)a + n <= RAM1) return be(c->ram + (a - RAM0), n);
    if (a >= IOBASE) return hw_get(c, a, n);
    return H->ev(EV_MEMRD, a, (u32)n, 0);
}
static void mem_wr(CPU *c, u32 a, int n, u32 v) {
    if (a >= RAM0 && (u64)a + n <= RAM1) { int i; for (i = 0; i < n; i++) c->ram[a - RAM0 + i] = (u8)(v >> (8 * (n - 1 - i))); return; }
    if (a >= IOBASE) { hw_put(c, a, n, v); return; }
    H->ev(EV_MEMWR, a, (u32)n, v);
}
static inline I dstep(I mode, I size) { return mode == 1 ? size : mode == 2 ? -size : 0; }
static void dma_run(CPU *c, int n) {
    static const int SZ[4] = {1, 2, 4, 16};
    HW *h = H; I cr = h->dmac_chcr[n], units, i, tc = cr >> 30 & 3; int size = SZ[cr >> 3 & 3], k, w = size < 4 ? size : 4;
    I ss = dstep(cr >> 12 & 3, size), ds = dstep(cr >> 14 & 3, size);
    if (cr & 1 << 24) h->ev(EV_UNMOD, UM_DMA_FLOAT, (u32)n, (u32)cr);
    units = tc == 0 ? 1 : tc == 1 ? (h->dmac_arcr[n] ? h->dmac_arcr[n] : 0x10000) : (h->dmac_tcr[n] ? h->dmac_tcr[n] : 1 << 24);
    for (i = 0; i < units; i++) {
        for (k = 0; k < size; k += w) mem_wr(c, (u32)(h->dmac_dar[n] + k), w, mem_rd(c, (u32)(h->dmac_sar[n] + k), w));
        h->dmac_sar[n] = U32(h->dmac_sar[n] + ss); h->dmac_dar[n] = U32(h->dmac_dar[n] + ds);
        h->dmac_tcr[n] = (h->dmac_tcr[n] - 1) & M24;
        if (tc == 1) h->dmac_arcr[n] = (h->dmac_arcr[n] - 1) & 0xFFFF;
        if (h->dmac_tcr[n] == 0) break;
    }
    h->dmac_done[n]++;
    if (h->dmac_tcr[n] == 0) {
        h->dmac_chfr[n] |= 1;
        if (cr & 1 << 28) { h->dmac_sar[n] = h->dmac_rsar[n]; h->dmac_dar[n] = h->dmac_rdar[n]; h->dmac_tcr[n] = h->dmac_rtcr[n]; }
    }
    if (tc == 1 && h->dmac_arcr[n] == 0 && cr >> 26 & 3) {
        if (cr >> 26 & 2) h->dmac_sar[n] = h->dmac_rsar[n];
        if (cr >> 26 & 1) h->dmac_dar[n] = h->dmac_rdar[n];
        h->dmac_arcr[n] = h->dmac_rarcr[n];
    }
}
static int dma_selects(HW *h, I rs) {
    int n;
    for (n = 0; n < 8; n++) if ((h->dmac_chcr[n] >> 8 & 0xF) == rs && h->dmac_chcr[n] & 1) return 1;
    return 0;
}
static int dma_request(CPU *c, I rs) {
    HW *h = H; int n, took = 0;
    for (n = 0; n < 8; n++)
        if ((h->dmac_chcr[n] >> 8 & 0xF) == rs && h->dmac_chcr[n] & 1 && h->dmac_dmaor & 1 && !(h->dmac_chfr[n] & 1) && !(h->dmac_dmafr & 6)) {
            dma_run(c, n); took = 1;
        }
    return took;
}
static const int ADC_N[2] = {28, 9}, ADC_AN0[2] = {0, 40}, ADC_NR[2] = {29, 10};
static int popc(u64 v) { int n = 0; while (v) { v &= v - 1; n++; } return n; }
static void adc_start(HW *h, int u) {
    I n = popc((u64)h->adc_ans[u]) + (h->adc_cer[u] & 0x800 ? 1 : 0);
    h->adc_busy[u] = imax(1, n) * 56; h->adc_ref[u] |= 0x80;
}
static void adc_trigger(HW *h, int u) { if ((h->adc_csr[u] & 3) == 2 && h->adc_busy[u] == NONE_) adc_start(h, u); }
static void adc_finish(CPU *c, int u) {
    HW *h = H; int i;
    for (i = 0; i < ADC_N[u]; i++)
        if (h->adc_ans[u] >> i & 1) {
            I v = h->analog[ADC_AN0[u] + i] & 0xFFF;
            h->adc_adr[u][1 + i] = h->adc_cer[u] & 0x8000 ? v : v << 4;
        }
    if (h->adc_cer[u] & 0x800) {
        static const I VOLT[4] = {0, 0, 0x800, 0xFFF}; I dv = h->adc_cer[u] >> 8 & 3, volt = VOLT[dv];
        h->adc_adr[u][0] = ((h->adc_cer[u] & 0x8000 ? volt : volt << 4) & ~3LL) | dv;
    }
    h->adc_scans[u]++;
    h->adc_ref[u] |= 1;
    if (dma_request(c, 0xC + u)) h->adc_ref[u] &= ~1LL;
    if (h->adc_csr[u] & 0x40 && h->adc_csr[u] & 0x80) adc_start(h, u);
    else {
        h->adc_busy[u] = NONE_; h->adc_ref[u] &= ~0x80LL;
        if (!(h->adc_csr[u] & 2)) h->adc_csr[u] &= ~0x80LL;
    }
}

/* ------------------------------------------------------------------ RSPI */
static void spi_finish(CPU *c, int n) {
    HW *h = H;
    if (h->rdone_t[n] != NONE_ && (I)c->s.icount >= h->rdone_t[n]) {
        h->rdone_t[n] = NONE_;
        if (h->rspi_spsr[n] & 0x80) h->rspi_spsr[n] |= 1;
        else { h->rspi_rx[n] = h->rdone_v[n]; h->rspi_spsr[n] |= 0x80; }
    }
}
static void spi_xfer(CPU *c, int n) {
    HW *h = H; u32 w = (u32)h->rspi_tx[n], back; h->rspi_tx[n] = NONE_;
    back = h->ev(EV_SPI, (u32)n, w, 0);
    h->rdone_t[n] = (I)c->s.icount + 64; h->rdone_v[n] = back & 0xFFFF; h->rspi_spsr[n] |= 0x20;
}

/* ------------------------------------------------------------------ registers: one table for all models */
enum { M_NONE, M_INTC, M_CMT, M_WDT, M_RCAN, M_ATUA, M_ATU, M_ATUB, M_ATUC, M_ATUD, M_ATUE, M_ATUF, M_ATUG, M_RSPI, M_DMAC, M_ADC, M_FCU, M_PORT };
enum { R_RO, R_PLAIN,                /* the field itself; writes masked (R_RO: not written) */
       R_IRQRR, R_IBCR, R_IBNR, R_CMSR, R_WDT, R_ENR, R_PSC, R_TCRA, R_TCNTA, R_ASR, R_BTIOR, R_BSR, R_B0, R_PIM, R_B6,
       R_SHL12, R_B4, R_B5, R_CTSTR, R_CTCR, R_CSR, R_CCNT, R_DTSTR, R_DTCR, R_DCNT, R_ESR, R_FSR, R_GSR, R_SPSR, R_SPDR,
       R_CHCR, R_CHFR, R_DMAFR, R_ADCSR, R_ADREF, R_AKEEP, R_ANSL, R_ANSH, R_PORT, R_FCU };
typedef struct { u32 a; u8 size, model, kind, n, m; u32 off; u32 mask; } Reg;
#define NREG 1024
#define RBASE 0xFFFE0000u
static Reg REG[NREG]; static int nreg = 1;
static u16 RMAP[0x20000];                                 /* byte address -> register, 0 none */
static u8 MMAP[0x20000];                                  /* byte address -> model (Bus.model) */
static void reg_(int model, u32 a, int size, int kind, int n, int m, size_t off, u32 mask) {
    Reg *r = &REG[nreg]; int i;
    r->a = a; r->size = (u8)size; r->model = (u8)model; r->kind = (u8)kind; r->n = (u8)n; r->m = (u8)m; r->off = (u32)off; r->mask = mask;
    for (i = 0; i < size; i++) RMAP[a + i - RBASE] = (u16)nreg;
    nreg++;
}
#define O(f) offsetof(HW, f)
#define ALL_ 0xFFFFFFFFu
static void build_regs(void) {
    static const struct { u32 lo, hi; int m; } RNG[] = {   /* Bus.models, in order: the first that has the address */
        {0xFFFE0800u, 0xFFFE0C40u, M_INTC}, {0xFFFEC000u, 0xFFFEC030u, M_CMT}, {0xFFFE0000u, 0xFFFE0008u, M_WDT},
        {0xFFFFD000u, 0xFFFFE000u, M_RCAN}, {0xFFFFF204u, 0xFFFFF240u, M_ATUA}, {0xFFFFF000u, 0xFFFFF240u, M_ATU},
        {0xFFFFF300u, 0xFFFFF360u, M_ATUB}, {0xFFFFF400u, 0xFFFFF4E0u, M_ATUC}, {0xFFFFF500u, 0xFFFFF560u, M_ATUD},
        {0xFFFFF700u, 0xFFFFF980u, M_ATUE}, {0xFFFFFA00u, 0xFFFFFD00u, M_ATUF}, {0xFFFFFE00u, 0xFFFFFEE0u, M_ATUG},
        {0xFFFFB000u, 0xFFFFC020u, M_RSPI}, {0xFFFE1000u, 0xFFFE1210u, M_DMAC}, {0xFFFFE800u, 0xFFFFEC60u, M_ADC},
        {0xFFFFA800u, 0xFFFFA920u, M_FCU}, {0xFFFE3800u, 0xFFFFCC00u, M_PORT}};
    static const u32 PDR[11] = {0xFFFE3802u, 0xFFFE3882u, 0xFFFE3902u, 0xFFFFC800u, 0xFFFFC810u, 0xFFFFC820u, 0xFFFFC830u,
                                0xFFFFC850u, 0xFFFFC860u, 0xFFFFC880u, 0xFFFFC8A0u};      /* A B C D E F G H J K L */
    static const u32 FCUR[][2] = {{0xFFFFA800u, 1}, {0xFFFFA810u, 1}, {0xFFFFA811u, 1}, {0xFFFFA820u, 2}, {0xFFFFA840u, 2},
        {0xFFFFA842u, 2}, {0xFFFFA850u, 2}, {0xFFFFA852u, 2}, {0xFFFFA854u, 2}, {0xFFFFA904u, 2}, {0xFFFFA90Cu, 1}, {0xFFFFA918u, 2},
        {0xFFFFA91Au, 2}, {0xFFFFA802u, 1}, {0xFFFFA900u, 1}, {0xFFFFA901u, 1}, {0xFFFFA902u, 2}, {0xFFFFA906u, 2}, {0xFFFFA90Au, 2},
        {0xFFFFA91Cu, 2}, {0xFFFFA91Eu, 2}};
    static const u8 SPIO[17][2] = {{0, 1}, {1, 1}, {2, 1}, {8, 1}, {9, 1}, {0xA, 1}, {0xC, 1}, {0xD, 1}, {0xE, 1}, {0x10, 2}, {0x12, 2},
        {0x14, 2}, {0x16, 2}, {0x18, 2}, {0x1A, 2}, {0x1C, 2}, {0x1E, 2}};
    static const u8 AK[2][7][2] = {{{4, 2}, {6, 2}, {8, 2}, {0xA, 2}, {0xC, 2}, {0x1C, 1}, {0x1E, 1}},
                                   {{0x10, 1}, {0x12, 1}, {0x14, 1}, {0x16, 1}, {0x18, 1}, {0x1C, 1}, {0x1E, 1}}};
    static int built = 0; int i, n, m; u32 b;
    if (built) return;
    built = 1;
    for (i = (int)(sizeof RNG / sizeof RNG[0]) - 1; i >= 0; i--)
        for (b = RNG[i].lo; b < RNG[i].hi; b++) MMAP[b - RBASE] = (u8)RNG[i].m;
    for (n = 1; n < 16; n++) reg_(M_INTC, n <= 8 ? 0xFFFE0810u + n - 1 : 0xFFFE0828u + n - 9, 1, R_PLAIN, n, 0, O(intc_sintr[n]), 1);
    for (n = 1; n < 30; n++) reg_(M_INTC, n <= 2 ? 0xFFFE0818u + 2 * (n - 1) : 0xFFFE0C00u + 2 * (n - 3), 2, R_PLAIN, n, 0, O(intc_ipr[n]), ALL_);
    reg_(M_INTC, 0xFFFE0800u, 2, R_PLAIN, 0, 0, O(intc_icr0), ALL_); reg_(M_INTC, 0xFFFE0802u, 2, R_PLAIN, 0, 0, O(intc_icr1), ALL_);
    reg_(M_INTC, 0xFFFE0806u, 2, R_IRQRR, 0, 0, O(intc_irqrr), 0);
    reg_(M_INTC, 0xFFFE080Cu, 2, R_IBCR, 0, 0, 0, 0); reg_(M_INTC, 0xFFFE080Eu, 2, R_IBNR, 0, 0, 0, 0);
    reg_(M_CMT, 0xFFFEC000u, 2, R_PLAIN, 0, 0, O(cmt_cmstr), 3);
    for (n = 0; n < 2; n++) {
        b = 0xFFFEC010u + 0x10 * n;
        reg_(M_CMT, b, 1, R_PLAIN, n, 0, O(cmt_cmcr[n]), 0x43); reg_(M_CMT, b + 1, 1, R_CMSR, n, 0, 0, 0);
        reg_(M_CMT, b + 2, 2, R_PLAIN, n, 0, O(cmt_cnt[n]), ALL_); reg_(M_CMT, b + 4, 2, R_PLAIN, n, 0, O(cmt_cor[n]), ALL_);
    }
    for (n = 0; n < 4; n++) reg_(M_WDT, 0xFFFE0000u + 2 * n, 2, R_WDT, n, 0, 0, 0);
    reg_(M_ATU, 0xFFFFF000u, 2, R_ENR, 0, 0, 0, 0); reg_(M_ATU, 0xFFFFF202u, 1, R_TCRA, 0, 0, 0, 0);
    for (n = 0; n < 4; n++) reg_(M_ATU, 0xFFFFF100u + 2 * n, 2, R_PSC, n, 0, 0, 0);
    reg_(M_ATUA, 0xFFFFF204u, 2, R_PLAIN, 0, 0, O(atua_tior1), 0xFFF); reg_(M_ATUA, 0xFFFFF206u, 2, R_PLAIN, 0, 0, O(atua_tior2), 0x3F3F);
    reg_(M_ATUA, 0xFFFFF208u, 1, R_ASR, 0, 0, 0, 0); reg_(M_ATUA, 0xFFFFF209u, 1, R_PLAIN, 0, 0, O(atua_tier), 0xBF);
    reg_(M_ATUA, 0xFFFFF220u, 4, R_TCNTA, 0, 0, 0, 0);
    for (n = 0; n < 6; n++) reg_(M_ATUA, 0xFFFFF228u + 4 * n, 4, R_RO, n, 0, O(atua_icr[n]), 0);
    reg_(M_ATUB, 0xFFFFF304u, 1, R_PLAIN, 0, 0, O(atub_tcr), 3); reg_(M_ATUB, 0xFFFFF305u, 1, R_BTIOR, 0, 0, 0, 0);
    reg_(M_ATUB, 0xFFFFF306u, 1, R_BSR, 0, 0, 0, 0); reg_(M_ATUB, 0xFFFFF307u, 1, R_PLAIN, 0, 0, O(atub_tier), 0x3F);
    reg_(M_ATUB, 0xFFFFF310u, 4, R_B0, 0, 0, 0, 0); reg_(M_ATUB, 0xFFFFF314u, 4, R_RO, 0, 0, O(atub_icrb0), 0);
    reg_(M_ATUB, 0xFFFFF318u, 4, R_PLAIN, 0, 0, O(atub_ocrb0), ALL_); reg_(M_ATUB, 0xFFFFF31Cu, 1, R_PLAIN, 0, 0, O(atub_tcntb1), 0xFF);
    reg_(M_ATUB, 0xFFFFF31Du, 1, R_PLAIN, 0, 0, O(atub_ocrb1), 0xFF); reg_(M_ATUB, 0xFFFFF320u, 4, R_RO, 0, 0, O(atub_icrb1), 0);
    reg_(M_ATUB, 0xFFFFF324u, 4, R_RO, 0, 0, O(atub_icrb2), 0); reg_(M_ATUB, 0xFFFFF330u, 4, R_PLAIN, 0, 0, O(atub_ldb), 0xFFFFFF);
    reg_(M_ATUB, 0xFFFFF334u, 4, R_PLAIN, 0, 0, O(atub_rldb), 0xFFFFFF00u); reg_(M_ATUB, 0xFFFFF338u, 2, R_PIM, 0, 0, 0, 0);
    reg_(M_ATUB, 0xFFFFF33Cu, 4, R_PLAIN, 0, 0, O(atub_tcntb2), 0xFFFFFF00u); reg_(M_ATUB, 0xFFFFF340u, 4, R_B6, 0, 0, 0, 0);
    reg_(M_ATUB, 0xFFFFF344u, 4, R_SHL12, 0, 0, O(atub_ocrb6), 0); reg_(M_ATUB, 0xFFFFF348u, 4, R_SHL12, 0, 0, O(atub_ocrb7), 0);
    reg_(M_ATUB, 0xFFFFF350u, 4, R_SHL12, 0, 0, O(atub_b3), 0); reg_(M_ATUB, 0xFFFFF354u, 4, R_B4, 0, 0, 0, 0);
    reg_(M_ATUB, 0xFFFFF358u, 4, R_B5, 0, 0, 0, 0); reg_(M_ATUB, 0xFFFFF35Cu, 4, R_SHL12, 0, 0, O(atub_cclr), 0);
    reg_(M_ATUC, 0xFFFFF400u, 1, R_CTSTR, 0, 0, 0, 0);
    for (n = 0; n < 5; n++) {
        b = 0xFFFFF440u + 0x20 * n;
        reg_(M_ATUC, b, 1, R_CTCR, n, 0, 0, 0); reg_(M_ATUC, b + 1, 1, R_PLAIN, n, 0, O(atuc_tier[n]), 0x1F);
        reg_(M_ATUC, b + 2, 2, R_PLAIN, n, 0, O(atuc_tior[n]), 0x7777); reg_(M_ATUC, b + 4, 1, R_CSR, n, 0, 0, 0);
        for (m = 0; m < 4; m++) reg_(M_ATUC, b + 8 + 4 * m, 4, R_PLAIN, n, m, O(atuc_gr[n][m]), 0xFFFFFF);
        reg_(M_ATUC, b + 0x18, 4, R_CCNT, n, 0, 0, 0);
    }
    reg_(M_ATUD, 0xFFFFF500u, 1, R_DTSTR, 0, 0, 0, 0);
    for (n = 0; n < 4; n++) {
        b = 0xFFFFF520u + 0x10 * n;
        for (m = 0; m < 2; m++) reg_(M_ATUD, b + 4 * m, 4, R_DCNT, n, m, 0, 0);
        reg_(M_ATUD, b + 0xC, 2, R_DTCR, n, 0, 0, 0);
    }
    reg_(M_ATUE, 0xFFFFF700u, 1, R_PLAIN, 0, 0, O(atue_tstre), 0x3F);
    for (n = 0; n < 6; n++) {
        b = 0xFFFFF800u + 0x40 * n;
        reg_(M_ATUE, b, 1, R_PLAIN, n, 0, O(atue_tcr[n]), 7); reg_(M_ATUE, b + 2, 1, R_PLAIN, n, 0, O(atue_tier[n]), 0xF);
        reg_(M_ATUE, b + 3, 1, R_PLAIN, n, 0, O(atue_rld[n]), 0xFF); reg_(M_ATUE, b + 8, 1, R_PLAIN, n, 0, O(atue_psc[n]), 7);
        reg_(M_ATUE, b + 0xC, 1, R_PLAIN, n, 0, O(atue_sstr[n]), 0xF); reg_(M_ATUE, b + 4, 1, R_ESR, n, 0, 0, 0);
        for (m = 0; m < 4; m++) {
            reg_(M_ATUE, b + 0x10 + 2 * m, 2, R_PLAIN, n, m, O(atue_cyl[n][m]), ALL_); reg_(M_ATUE, b + 0x18 + 2 * m, 2, R_PLAIN, n, m, O(atue_dtr[n][m]), ALL_);
            reg_(M_ATUE, b + 0x20 + 2 * m, 2, R_PLAIN, n, m, O(atue_crld[n][m]), ALL_); reg_(M_ATUE, b + 0x28 + 2 * m, 2, R_PLAIN, n, m, O(atue_drld[n][m]), ALL_);
            reg_(M_ATUE, b + 0x30 + 2 * m, 2, R_PLAIN, n, m, O(atue_cnt[n][m]), ALL_);
        }
    }
    reg_(M_ATUF, 0xFFFFFA04u, 4, R_PLAIN, 0, 0, O(atuf_tstr), 0xFFFFF);
    for (n = 0; n < 20; n++) {
        b = 0xFFFFFA80u + 0x20 * n;
        reg_(M_ATUF, b, 1, R_PLAIN, n, 0, O(atuf_tcr[n]), 0xFF); reg_(M_ATUF, b + 1, 1, R_PLAIN, n, 0, O(atuf_tier[n]), 0xFF);
        reg_(M_ATUF, b + 3, 1, R_FSR, n, 0, O(atuf_tsr[n]), 0); reg_(M_ATUF, b + 0x10, 4, R_PLAIN, n, 0, O(atuf_high[n]), ALL_);
        reg_(M_ATUF, b + 0x18, 4, R_PLAIN, n, 0, O(atuf_period[n]), ALL_);
    }
    reg_(M_ATUG, 0xFFFFFE01u, 1, R_PLAIN, 0, 0, O(atug_tstr), 0x3F);
    for (n = 0; n < 6; n++) {
        b = 0xFFFFFE80u + 0x10 * n;
        reg_(M_ATUG, b, 1, R_PLAIN, n, 0, O(atug_tcr[n]), 0x73); reg_(M_ATUG, b + 1, 1, R_GSR, n, 0, 0, 0);
        reg_(M_ATUG, b + 4, 2, R_PLAIN, n, 0, O(atug_cnt[n]), ALL_); reg_(M_ATUG, b + 6, 2, R_PLAIN, n, 0, O(atug_ocr[n]), ALL_);
    }
    for (n = 0; n < 3; n++) {
        b = 0xFFFFB000u + 0x800 * n;
        for (i = 0; i < 17; i++) reg_(M_RSPI, b + SPIO[i][0], SPIO[i][1], R_PLAIN, n, i, O(rkeep[n][i]), ALL_);
        reg_(M_RSPI, b + 3, 1, R_SPSR, n, 0, 0, 0); reg_(M_RSPI, b + 4, 2, R_SPDR, n, 0, 0, 0);
    }
    for (n = 0; n < 8; n++) {
        b = 0xFFFE1000u + 0x10 * n;
        reg_(M_DMAC, b, 4, R_PLAIN, n, 0, O(dmac_sar[n]), ALL_); reg_(M_DMAC, b + 4, 4, R_PLAIN, n, 0, O(dmac_dar[n]), ALL_);
        reg_(M_DMAC, b + 8, 4, R_PLAIN, n, 0, O(dmac_tcr[n]), ALL_); reg_(M_DMAC, b + 0xC, 4, R_CHCR, n, 0, 0, 0);
        reg_(M_DMAC, b + 0x8C, 1, R_CHFR, n, 0, 0, 0); reg_(M_DMAC, b + 0x8E, 2, R_PLAIN, n, 0, O(dmac_temsk[n]), ALL_);
        reg_(M_DMAC, b + 0x100, 4, R_PLAIN, n, 0, O(dmac_rsar[n]), ALL_); reg_(M_DMAC, b + 0x104, 4, R_PLAIN, n, 0, O(dmac_rdar[n]), ALL_);
        reg_(M_DMAC, b + 0x108, 4, R_PLAIN, n, 0, O(dmac_rtcr[n]), ALL_);
        if (n >= 4) { reg_(M_DMAC, b + 0x10C, 2, R_PLAIN, n, 0, O(dmac_arcr[n]), ALL_); reg_(M_DMAC, b + 0x10E, 2, R_PLAIN, n, 0, O(dmac_rarcr[n]), ALL_); }
    }
    reg_(M_DMAC, 0xFFFE1200u, 2, R_PLAIN, 0, 0, O(dmac_dmaor), ALL_); reg_(M_DMAC, 0xFFFE1204u, 1, R_DMAFR, 0, 0, O(dmac_dmafr), 0);
    for (n = 0; n < 2; n++) {
        b = 0xFFFFE800u + 0x400 * n;
        reg_(M_ADC, b, 1, R_ADCSR, n, 0, 0, 0); reg_(M_ADC, b + 2, 1, R_ADREF, n, 0, 0, 0); reg_(M_ADC, b + 0x30, 2, R_PLAIN, n, 0, O(adc_cer[n]), 0x8F81);
        for (i = 0; i < ADC_NR[n]; i++) reg_(M_ADC, b + 0x3E + 2 * i, 2, R_RO, n, i, O(adc_adr[n][i]), 0);
        for (i = 0; i < 7; i++) reg_(M_ADC, b + AK[n][i][0], AK[n][i][1], R_AKEEP, n, i, O(akeep[n][i]), 0);
    }
    reg_(M_ADC, 0xFFFFE820u, 2, R_ANSL, 0, 0, 0, 0); reg_(M_ADC, 0xFFFFE822u, 2, R_ANSH, 0, 0, 0, 0);
    reg_(M_ADC, 0xFFFFEC20u, 2, R_PLAIN, 1, 0, O(adc_ans[1]), 0x1FF);
    for (n = 0; n < 11; n++) reg_(M_PORT, n < 3 ? PDR[n] + 0x1C : PDR[n] + 2, 2, R_PORT, n, 0, PDR[n] - IOBASE, (n < 3 ? PDR[n] + 4 : PDR[n] + 0xC) - IOBASE);
    for (i = 0; i < (int)(sizeof FCUR / sizeof FCUR[0]); i++) reg_(M_FCU, FCUR[i][0], (int)FCUR[i][1], R_FCU, 0, 0, 0, 0);
}
#define FLD(r) (*(I *)((u8 *)h + (r)->off))
static inline I io16(HW *h, u32 o) { return (I)h->io[o] << 8 | h->io[o + 1]; }

/* write 0 to flags that were read as 1 */
static inline I wsr(I *sr, I *read1, I v, I mask) { I clr = *read1 & ~v & mask; *sr &= ~clr; *read1 &= ~clr; return clr; }

static I reg_get(CPU *c, const Reg *r) {
    HW *h = H; int n = r->n;
    switch (r->kind) {
    case R_RO: case R_PLAIN: case R_IRQRR: case R_FSR: case R_DMAFR: case R_AKEEP: return FLD(r);
    case R_IBCR: return c->s.ibcr;
    case R_IBNR: return c->s.ibnr;
    case R_CMSR: if (h->cmt_cmsr[n]) h->cmt_cmsr_read[n] = 1; return h->cmt_cmsr[n];
    case R_WDT: return h->wdt_v[n];
    case R_ENR: return h->atu_enr;
    case R_PSC: return h->atu_pscr[n];
    case R_TCRA: return h->atu_tcra;
    case R_TCNTA: return tcnta_at(h, now_(c));
    case R_ASR: h->atua_read1 |= h->atua_tsr; return h->atua_tsr;
    case R_BTIOR: return h->atub_tior;
    case R_BSR: h->atub_read1 |= h->atub_tsr; return h->atub_tsr;
    case R_B0: return tcntb0(h, now_(c));
    case R_PIM: return h->atub_pim;
    case R_B6: return b6_at(h, now_(c)) << 12;
    case R_SHL12: return FLD(r) << 12;
    case R_B4: return b4_at(h, now_(c)) << 12;
    case R_B5: return b5_at(h, now_(c)) << 12;
    case R_CTSTR: return h->atuc_tstr;
    case R_CTCR: return h->atuc_tcr[n];
    case R_CSR: h->atuc_read1[n] |= h->atuc_tsr[n]; return h->atuc_tsr[n];
    case R_CCNT: return c_cnt(h, n, now_(c));
    case R_DTSTR: return h->atud_tstr;
    case R_DTCR: return h->atud_tcr[n];
    case R_DCNT: return d_cnt(h, n, r->m, now_(c));
    case R_ESR: h->atue_read1[n] |= h->atue_tsr[n]; return h->atue_tsr[n];
    case R_GSR: h->atug_read1[n] |= h->atug_tsr[n]; return h->atug_tsr[n];
    case R_SPSR: spi_finish(c, n); h->rspi_read1[n] |= h->rspi_spsr[n]; return h->rspi_spsr[n];
    case R_SPDR: spi_finish(c, n); return h->rspi_rx[n];
    case R_CHCR: return h->dmac_chcr[n];
    case R_CHFR: h->dmac_read1[n] |= h->dmac_chfr[n]; return h->dmac_chfr[n];
    case R_ADCSR: return h->adc_csr[n];
    case R_ADREF: h->adc_read1[n] |= h->adc_ref[n] & 1; return h->adc_ref[n];
    case R_ANSL: return h->adc_ans[0] & 0xFFFF;
    case R_ANSH: return h->adc_ans[0] >> 16;
    case R_PORT: {
        I d = io16(h, r->off), o = io16(h, r->mask), lv; int b;
        if (h->timed_next <= h->board_now) h->ev(EV_TIMED, 0, 0, 0);
        lv = h->pins[n];
        for (b = 0; b < 16; b++) if (~o >> b & 1) h->seen_pin[n][b][lv >> b & 1]++;
        return ((lv & ~o) | (d & o)) & 0xFFFF; }
    }
    return 0;
}
static void reg_put(CPU *c, const Reg *r, I v) {
    HW *h = H; int n = r->n;
    switch (r->kind) {
    case R_PLAIN: FLD(r) = v & r->mask; break;
    case R_IRQRR: case R_DMAFR: case R_FSR: FLD(r) &= v; break;
    case R_IBCR: c->s.ibcr = (u32)v & 0xFFFE; break;
    case R_IBNR: c->s.ibnr = ((u32)v & 0xE000) | (c->s.ibnr & 0xF); break;
    case R_CMSR: if (!(v & 1) && h->cmt_cmsr_read[n]) { h->cmt_cmsr[n] = 0; h->cmt_cmsr_read[n] = 0; } break;
    case R_WDT: h->wdtw[n]++; h->wdt_v[n] = v & 0xFF; break;
    case R_ENR: atu_freeze(c); h->atu_enr = v & 0x3FF; break;
    case R_PSC: atu_freeze(c); h->atu_pscr[n] = v & 0x3FF; break;
    case R_TCRA: atu_freeze(c); h->atu_tcra = v; break;
    case R_TCNTA: h->atu_a_base = v; h->atu_a_t0 = now_(c); break;
    case R_ASR: wsr(&h->atua_tsr, &h->atua_read1, v, 0xBF); break;
    case R_BTIOR: b_settle(h, now_(c)); h->atub_tior = v & 0xF9; break;
    case R_BSR: wsr(&h->atub_tsr, &h->atub_read1, v, 0xF); break;
    case R_B0: h->atub_b0_base = v; h->atub_b0_t0 = now_(c); h->atub_b0_cmp = 0; break;
    case R_PIM: h->atub_pim = v & 0xFFF ? v & 0xFFF : 1; break;
    case R_B6: h->atub_b6_base = v >> 12 & M20; h->atub_b6_t0 = now_(c); break;
    case R_SHL12: FLD(r) = v >> 12; break;
    case R_B4: h->atub_b4_base = v >> 12 & M20; h->atub_b4_t0 = now_(c); break;
    case R_B5: b_settle(h, now_(c)); h->atub_b5 = v >> 12 & M20; break;
    case R_CTSTR: for (n = 0; n < 5; n++) c_freeze(c, n); h->atuc_tstr = v & 0x1F; break;
    case R_CTCR: c_freeze(c, n); h->atuc_tcr[n] = v; break;
    case R_CSR: { I clr = wsr(&h->atuc_tsr[n], &h->atuc_read1[n], v, 0x1F); h->atuc_tcr[n] &= ~((clr & 0xF) << 4); break; }
    case R_CCNT: h->atuc_base[n] = v & M24; h->atuc_t0[n] = now_(c); h->atuc_seen[n] = h->atuc_base[n]; break;
    case R_DTSTR: d_freeze(c); h->atud_tstr = v & 0xF; break;
    case R_DTCR: d_freeze(c); h->atud_tcr[n] = v & 0x7777; break;
    case R_DCNT: h->atud_base[n][r->m] = v; h->atud_t0[n][r->m] = now_(c); break;
    case R_ESR: wsr(&h->atue_tsr[n], &h->atue_read1[n], v, 0xFF); break;
    case R_GSR: wsr(&h->atug_tsr[n], &h->atug_read1[n], v, 3); break;
    case R_SPSR:
        spi_finish(c, n); wsr(&h->rspi_spsr[n], &h->rspi_read1[n], v, 0xA5);
        if (!(h->rspi_spsr[n] & 0x20) && h->rspi_tx[n] != NONE_) spi_xfer(c, n);
        break;
    case R_SPDR: if (h->rspi_spsr[n] & 0x20) h->rspi_tx[n] = v & 0xFFFF; break;
    case R_CHCR: {
        I old = h->dmac_chcr[n], rs = v >> 8 & 0xF; h->dmac_chcr[n] = v;
        if (v & 1 && !(old & 1) && rs == 4) dma_run(c, n);
        if (v & 1 && rs == 8) h->ev(EV_UNMOD, UM_DMA_RS8, (u32)n, (u32)v);
        break; }
    case R_CHFR: wsr(&h->dmac_chfr[n], &h->dmac_read1[n], v, 0x11); break;
    case R_ADCSR: {
        I old = h->adc_csr[n]; h->adc_csr[n] = v & 0xD3;
        if ((v & 3) == 3) h->ev(EV_UNMOD, UM_ADC_EXT, (u32)n, (u32)v);
        if (v & 0x80 && !(old & 0x80)) adc_start(h, n);
        else if (!(v & 0x80) && old & 0x80) { h->adc_busy[n] = NONE_; h->adc_ref[n] &= ~0x80LL; }
        break; }
    case R_ADREF: if (h->adc_read1[n] && !(v & 1)) { h->adc_ref[n] &= ~1LL; h->adc_read1[n] = 0; } break;
    case R_AKEEP: {
        u32 lo = r->a & 0xFF; FLD(r) = v;
        if (v && (lo == 4 || lo == 0xA || lo == 0x10 || lo == 0x16)) h->ev(EV_UNMOD, UM_ADC_INT, r->a, (u32)v);
        break; }
    case R_ANSL: h->adc_ans[0] = (h->adc_ans[0] & ~0xFFFFLL) | v; break;
    case R_ANSH: h->adc_ans[0] = (h->adc_ans[0] & 0xFFFF) | (v & 0xFFF) << 16; break;
    }
}
static inline u64 mk_(int nbytes) { return (1ull << (8 * nbytes)) - 1; }
static inline const Reg *reg_at(u32 a, int model) {
    const Reg *r;
    if (a < RBASE) return NULL;
    r = &REG[RMAP[a - RBASE]];
    return r->size && r->model == model ? r : NULL;
}
static u32 io_rd(HW *h, u32 a, int n) { u32 v = 0; int i; for (i = 0; i < n; i++) v = v << 8 | h->io[a - IOBASE + i]; return v; }

/* model.rd, or the stub store when no model has a register at a (Bus._rd / mem_rd without the log) */
static u32 hw_get(CPU *c, u32 a, int n) {
    int m = a >= RBASE ? MMAP[a - RBASE] : M_NONE, i = 0; const Reg *r; u64 out = 0;
    if (m == M_RCAN) return can_rd(H, a, n);
    if (!m || !(r = reg_at(a, m))) return io_rd(H, a, n);
    if (m == M_FCU) return c->rd(a, n);
    if (r->a == a && r->size == n) return (u32)reg_get(c, r) & (u32)mk_(n);
    while (i < n) {                                          /* periph.Regs.rd */
        int off, take; u64 v;
        r = reg_at(a + i, m);
        if (!r || a + i < a) { out <<= 8; i++; continue; }
        v = (u64)reg_get(c, r) & mk_(r->size);
        off = (int)(a + i - r->a); take = r->size - off; if (take > n - i) take = n - i;
        out = out << (8 * take) | (v >> (8 * (r->size - off - take)) & mk_(take));
        i += take;
    }
    return (u32)out;
}
static void hw_put(CPU *c, u32 a, int n, u32 v) {
    int m = a >= RBASE ? MMAP[a - RBASE] : M_NONE, i = 0; const Reg *r; HW *h = H;
    if (m == M_RCAN) { can_wr(h, a, n, v); return; }
    if (!m || m == M_PORT || !(r = reg_at(a, m))) {
        for (i = 0; i < n; i++) { h->io[a - IOBASE + i] = (u8)(v >> (8 * (n - 1 - i))); h->io_set[a - IOBASE + i] = 1; }
        return;
    }
    if (m == M_FCU) { c->wr(a, n, v); return; }
    while (i < n) {                                          /* periph.Regs.wr */
        int off, take; u64 part;
        r = reg_at(a + i, m);
        if (!r || a + i < a) { i++; continue; }
        off = (int)(a + i - r->a); take = r->size - off; if (take > n - i) take = n - i;
        part = (u64)v >> (8 * (n - i - take)) & mk_(take);
        if (r->kind != R_RO) {
            if (take == r->size) reg_put(c, r, (I)part);
            else {
                u64 cur = (u64)reg_get(c, r) & mk_(r->size); int sh = 8 * (r->size - off - take); u64 mk = mk_(take) << sh;
                reg_put(c, r, (I)((cur & ~mk) | part << sh));
            }
        }
        i += take;
    }
}

/* bus.log / bus.first */
static void log_grow(CPU *c) {
    u32 cap = c->lg_cap ? c->lg_cap * 2 : 1u << 14, i; struct LogE *o = c->lg, *q = (struct LogE *)calloc(cap, sizeof *q);
    for (i = 0; i < c->lg_cap; i++) if (o[i].n) {
        u32 k = (o[i].pc * 2654435761u ^ o[i].a * 40503u ^ o[i].sd * 97u) & (cap - 1);
        while (q[k].n) k = (k + 1) & (cap - 1);
        q[k] = o[i];
    }
    free(o); c->lg = q; c->lg_cap = cap;
}
static void io_log(CPU *c, u32 pc, u32 a, u32 sd, u32 v) {
    u32 k;
    if (c->lg_n * 2 >= c->lg_cap) log_grow(c);
    k = (pc * 2654435761u ^ a * 40503u ^ sd * 97u) & (c->lg_cap - 1);
    for (;; k = (k + 1) & (c->lg_cap - 1)) {
        struct LogE *e = &c->lg[k];
        if (!e->n) { e->pc = pc; e->a = a; e->sd = sd; e->first = v; e->n = 1; c->lg_n++; return; }
        if (e->pc == pc && e->a == a && e->sd == sd) { e->n++; return; }
    }
}
static u32 hw_rd(CPU *c, u32 a, int n) { u32 v = hw_get(c, a, n); io_log(c, c->s.pc, a, (u32)n, v); return v; }
static void hw_wr(CPU *c, u32 a, int n, u32 v) { io_log(c, c->s.pc, a, (u32)n | 0x100u, v); hw_put(c, a, n, v); }

/* ------------------------------------------------------------------ INTC.pending: highest level, then lowest vector */
typedef struct { I lv, v; } Best;
static inline void cand(HW *h, Best *b, I v) {
    I n = h->vec_ipr[v][0], lv = n ? h->intc_ipr[n] >> h->vec_ipr[v][1] & 0xF : 0;
    if (lv && (lv > b->lv || (lv == b->lv && v < b->v))) { b->lv = lv; b->v = v; }
}
static Best pending(HW *h) {
    static const I ICIA[6] = {152, 153, 156, 157, 160, 161}, CV[2][4] = {{456, 457, 458, 460}, {464, 465, 466, 468}};
    Best b = {0, 0}; int n, m; I f;
    for (n = 15; n > 0; n--) if (h->intc_sintr[n]) { b.lv = n; b.v = 108 - n; break; }
    for (n = 0; n < 2; n++) if (h->cmt_cmsr[n] && h->cmt_cmcr[n] & 0x40) cand(h, &b, 140 + 4 * n);
    for (n = 0; n < 2; n++) {
        f = can_irr(h, n) & ~h->rcan_imr[n];
        if (!f) continue;
        if (f & 0x0078) cand(h, &b, CV[n][0]);
        if (f & 0xFE81) cand(h, &b, CV[n][1]);
        if (f & 0x0006) cand(h, &b, CV[n][2]);
        if (f & 0x0100) cand(h, &b, CV[n][3]);
    }
    f = h->atua_tsr & h->atua_tier;
    if (f) { for (n = 0; n < 6; n++) if (f >> n & 1) cand(h, &b, ICIA[n]); if (f & 0x80) cand(h, &b, 164); }
    f = h->atub_tsr & h->atub_tier;
    if (f & 1) cand(h, &b, 168);
    if (f & 2) cand(h, &b, 173);
    if (f & 4) cand(h, &b, 169);
    if (f & 8) cand(h, &b, 172);
    for (n = 0; n < 5; n++) if ((f = h->atuc_tsr[n] & h->atuc_tier[n]) != 0) for (m = 0; m < 5; m++) if (f >> m & 1) cand(h, &b, 176 + 8 * n + m);
    for (n = 0; n < 6; n++) if ((f = h->atue_tsr[n] & h->atue_tier[n]) != 0) for (m = 0; m < 4; m++) if (f >> m & 1) cand(h, &b, 288 + 4 * n + m);
    for (n = 0; n < 20; n++) if (h->atuf_tsr[n] & h->atuf_tier[n] & 1) cand(h, &b, 312 + n);
    for (n = 0; n < 6; n++) if (h->atug_tsr[n] & h->atug_tcr[n] & 1) cand(h, &b, 368 + n);
    for (n = 0; n < 8; n++) if (h->dmac_chfr[n] & 1 && h->dmac_chcr[n] & 4) cand(h, &b, 108 + 4 * n);
    for (n = 0; n < 2; n++) if (h->adc_ref[n] & 1 && h->adc_csr[n] & 0x10 && !dma_selects(h, 0xC + n)) cand(h, &b, 392 + 4 * n);
    return b;
}

/* ------------------------------------------------------------------ Bus.tick and Chip.run */
static void hw_tick(CPU *c, I pclk) {
    HW *h = H; I t = now_(c); int n;
    cmt_tick(h, pclk); can_tick(h, pclk); b_tick(h, t);
    for (n = 0; n < 5; n++) c_check(h, n, t);
    e_tick(h, pclk); f_tick(h, t); g_tick(h, pclk);
    for (n = 0; n < 2; n++) if (h->adc_busy[n] != NONE_) { h->adc_busy[n] -= pclk; if (h->adc_busy[n] <= 0) adc_finish(c, n); }
    for (n = 0; n < 2; n++) if (h->adc_ref[n] & 1 && dma_request(c, 0xC + n)) h->adc_ref[n] &= ~1LL;
    if (h->plant_left >= 0) {                                /* -1: no plant models */
        h->plant_pend += pclk;
        if (h->plant_pend >= h->plant_left) { I p = h->plant_pend; h->plant_pend = 0; h->ev(EV_PLANT, (u32)p, 0, 0); }
    }
}
EXPORT void sh_hw_run(CPU *c, u64 count, u32 chunk) {
    HW *h = H; u64 end = c->s.icount + count;
    while (c->s.icount < end) {
        I k = imin((I)chunk, (I)(end - c->s.icount)), now = now_(c), u, t0 = (I)c->s.icount; int n; Best b;
#define LIM(e) do { u = (e); if (u != NONE_ && u * 4 < k) k = u * 4; } while (0)
        for (n = 0; n < 2; n++) if (h->cmt_cmstr >> n & 1)
            LIM((((h->cmt_cor[n] - h->cmt_cnt[n]) & 0xFFFF) + 1) * CMT_DIV[h->cmt_cmcr[n] & 3] - h->cmt_frac[n]);
        for (n = 0; n < 6; n++) { I d = g_period(h, n); if (d != NONE_) LIM(g_left(h, n) * d - h->atug_frac[n]); }
        LIM(w_until(h, now));
        for (n = 0; n < 5; n++) LIM(c_until(h, n, now));
        if (k < 1) k = 1;
        sh_run(c, (u64)k);
        h->slices++;
        h->board_now = (I)c->s.icount;
        w_advance(h, now_(c));
        hw_tick(c, ((I)c->s.icount - t0) >> 2);
        b = pending(h);
        if (b.lv && sh_interrupt(c, (u32)b.v, (u32)b.lv)) h->taken[b.v]++;
    }
}

/* ------------------------------------------------------------------ for sh7254c.py */
EXPORT u32 sh_hw_sizeof(void) { return (u32)sizeof(HW); }
/* mem: sh_hw_sizeof() zero bytes, kept by the caller for as long as the CPU runs */
EXPORT void sh_hw_new(CPU *c, ev_fn ev, HW *mem) { build_regs(); H = mem; H->ev = ev; }
/* mem is going away: drop it, and the access log */
EXPORT void sh_hw_free(CPU *c) { free(c->lg); c->lg = NULL; c->lg_cap = c->lg_n = 0; H = NULL; }
static const struct { const char *name, *dims; char type; u32 off; } FIELDS[] = {
#define STR_(...) #__VA_ARGS__
#define STR(...) STR_(__VA_ARGS__)
#define X(n, d) {#n, "" STR(d), 'q', (u32)offsetof(HW, n)},
#define D(n, d) {#n, "" STR(d), 'd', (u32)offsetof(HW, n)},
#define B(n, d) {#n, "" STR(d), 'B', (u32)offsetof(HW, n)},
    HW_FIELDS(X, D, B)
#undef X
#undef D
#undef B
};
/* field i: its name, dimensions as "[6][4]", type and offset; 0 past the last one */
EXPORT int sh_hw_field(u32 i, const char **name, const char **dims, u32 *type, u32 *off) {
    if (i >= sizeof FIELDS / sizeof FIELDS[0]) return 0;
    *name = FIELDS[i].name; *dims = FIELDS[i].dims; *type = (u32)FIELDS[i].type; *off = FIELDS[i].off;
    return 1;
}
EXPORT u32 sh_hw_rd(CPU *c, u32 a, int n) { return hw_rd(c, a, n); }
EXPORT void sh_hw_wr(CPU *c, u32 a, int n, u32 v) { hw_wr(c, a, n, n == 1 ? v & 0xFF : n == 2 ? v & 0xFFFF : v); }
EXPORT u32 sh_hw_get(CPU *c, u32 a, int n) { return mem_rd(c, a, n); }
EXPORT void sh_hw_put(CPU *c, u32 a, int n, u32 v) { mem_wr(c, a, n, v); }
EXPORT void sh_hw_advance(CPU *c, u64 now) { w_advance(H, (I)now); }
EXPORT u32 sh_hw_log(CPU *c, struct LogE **p) { *p = c->lg; return c->lg_cap; }
EXPORT void sh_hw_log_clear(CPU *c) { if (c->lg) memset(c->lg, 0, c->lg_cap * sizeof *c->lg); c->lg_n = 0; }
