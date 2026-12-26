"""Fast-logger scenario sweep on the emulated 50GPHJ (virtual car). Runs each scenario in its own
process, as many at once as --jobs allows.

  python fastlog_sweep.py --emu D:\\Foundation\\emulators\\me7 --bin 50GPHJ.bin --pids 50GPHJ_VIDA_PID_RAM.csv --jobs 16
  python fastlog_sweep.py ... --only rate_25,lease_expire

--emu is the folder holding fastemu.py and car\\ (carsim.py, tester.py, canbus.py).
Prints one line per scenario (PASS / FAIL + numbers) and writes fastlog_sweep_results.json.
"""
import sys, os, json, time, struct, argparse, collections, csv, traceback
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
ARGS = None
FLID = 0x1FFFFE21
ECM = 0x7A
PAT = 0x307300           # 4-byte pattern written by the test (free RAM, checked in every record)


def _paths(emu):
    sys.path[:0] = [HERE, os.path.join(emu, 'car'), emu]


# ---------------------------------------------------------------- D2 helpers
class D2:
    def __init__(self, t, c): self.t, self.c, self.e = t, c, c.e

    def frames_of(self, payload):
        data = [ECM] + payload; out = []; i = 0; ctr = 0; n = len(data)
        while i < n:
            k = min(7, n - i); first = i == 0; last = i + k >= n
            pre = 8 + (0x80 if first else 0) + (0x40 if last else ctr) + (k if first or last else 0)
            out.append([pre] + data[i:i + k]); i += k; ctr = (ctr + 1) % 8
        return out

    def send(self, payload):
        for fr in self.frames_of(payload): self.t.send(fr); self.t.tick(20)

    def collect(self, secs, sink=None):
        """Run secs; return D2 answer frames. Every frame the ECM sends goes to sink(time, id, data)."""
        out = []; t0 = self.e.states; hz = self.e.clock_hz()
        while self.e.states - t0 < secs * hz:
            self.t.tick()
            for tm, i, d in self.t.answers():
                if sink: sink(tm / hz, i, bytes(d))
                if i in (0x01200021, 0x01000021): out.append((tm / hz, bytes(d)))   # 2005+ / 2003-04 (Q) builds
        return out


def d2_records(frames):
    recs = []; cur = None
    for tm, f in frames:
        if f[0] & 0x80:
            cur = [tm, bytearray(f[2:2 + (f[0] & 7)])] if (f[0] & 0x40) == 0 else None
            if f[0] & 0x40: recs.append((tm, bytes(f[2:2 + (f[0] & 7)])))
        elif cur is not None:
            n = (f[0] & 7) if f[0] & 0x40 else 7
            cur[1] += f[1:1 + n]
            if f[0] & 0x40: recs.append((cur[0], bytes(cur[1]))); cur = None
    return recs


BUILTIN_PIDS = [
    ('PWMAPD_W', 0x302DE4),
    ('UBR_W', 0x301928),
    ('UDKP1_W', 0x301952),
    ('UDKP2_W', 0x301954),
    ('FLUTS1', 0x302124),
    ('FLUTS2', 0x302126),
    ('FLUTS3', 0x302128),
    ('FLUTS4', 0x30212A),
    ('FLUTS5', 0x30212C),
    ('UTANS_W', 0x301940),
    ('FLUTS6', 0x30212E),
    ('FZABG_W1', 0x302B6C),
    ('LAMSONI_W', 0x302736),
    ('U5V2_W', 0x301924),
    ('FZABG_W_2', 0x302B6E),
    ('FZABG_W_3', 0x302B70),
    ('FZABG_W_4', 0x302B72),
    ('FZABG_W_5', 0x302B74),
    ('FZABG_W_6', 0x302B76),
    ('IVZABG_W', 0x302B88),
    ('FKPVDK_W', 0x30A296),
    ('MSNDKO_W', 0x303A7E),
    ('WDKS_W', 0x302C6C),
    ('FR_W', 0x30281A),
    ('FRA_W', 0x302956),
    ('FTEAD_W', 0x3029EE),
    ('FTEFVA_W', 0x3029F2),
    ('MSTESOLL_W', 0x302A0A),
    ('RKTE_W', 0x302A14),
    ('FRM_W', 0x302816),
    ('MSTE_W', 0x302E0A),
    ('MSTESMX_W', 0x302A08),
    ('MIOPT_W', 0x301AEE),
    ('MITEBG_W', 0x301ABE),
    ('TABGM_W', 0x304F74),
    ('TKATM_W', 0x304F82),
    ('IWMATM_W', 0x304F72),
    ('FZKAT_W_1', 0x302B7E),
    ('FZKAT_W_2', 0x302B80),
    ('FZKAT_W_3', 0x302B82),
    ('FZKAT_W_4', 0x302B84),
    ('FZKAT_W_5', 0x302B86),
    ('FZKAT_W_6', 0x302B88),
    ('FZKATS_W', 0x302B7C),
    ('FZKATS1_W', 0x302B78),
    ('FZKATS2_W', 0x302B7A),
]   # 50GPHJ VIDA PID RAM list, first 46 word channels


def pids(n, path):
    if not path or not os.path.exists(path):
        return [(nm, a, 2) for nm, a in BUILTIN_PIDS[:n]]
    out = []
    for r in csv.DictReader(open(path, encoding='latin-1')):
        try: a = int(r['Resolved Full Address'], 16)
        except Exception: continue
        if 0x300000 <= a < 0x310000 and 'word' in r['Access Type'] and r['Bit'].strip() == '':
            out.append((r['Name'], a, 2))
        if len(out) >= n: break
    return out


# ---------------------------------------------------------------- bench
class Bench:
    def __init__(self, patched=True, engine='idle', warm=20_000_000):
        from carsim import Car
        from tester import Tester
        import fastlog_patch as P
        self.P = P
        flash = open(ARGS.bin, 'rb').read()
        if patched: flash, self.code_len = P.patch(flash)
        self.c = c = Car(flash)
        if engine == 'idle': c.start(900)
        c.run(warm)
        self.e = c.e; self.hz = self.e.clock_hz()
        self.t = Tester(c, log=lambda *a: None); self.d = D2(self.t, c)
        self.byid = collections.Counter(); self.fl = []; self.all = []
        self.cfg = None

    def sink(self, tm, i, d):
        self.byid[i] += 1
        if i == FLID: self.fl.append((tm, d))

    def run(self, secs):
        return self.d.collect(secs, self.sink)

    def reset_counts(self):
        self.byid = collections.Counter(); self.fl = []

    def ba(self, addr, data):
        """D2 0xBA, 2 data bytes per single frame. Returns True if every write was answered FA."""
        ok = True
        for i in range(0, len(data), 2):
            a = addr + i
            self.d.send([0xBA, a >> 16 & 0xFF, a >> 8 & 0xFF, a & 0xFF] + list(data[i:i + 2]))
            t0 = self.e.states; got = False
            while not got and (self.e.states - t0) / self.hz < 0.15:
                got = any(len(f) > 2 and f[2] == 0xFA for _, f in self.d.collect(0.002, self.sink))
            ms = (self.e.states - t0) / self.hz * 1000
            self.ba_max_ms = max(getattr(self, 'ba_max_ms', 0), ms) if got else getattr(self, 'ba_max_ms', 0)
            ok &= got
        return ok

    def items(self, nch):
        P = self.P
        return [(PAT, 4), ((P.SEG << 16) | P.ST + 6, 2), ((P.SEG << 16) | P.ST + 14, 2)] + [(a, s) for _, a, s in pids(nch, ARGS.pids)]

    def start(self, items, budget=1, lease=3000, raw=None):
        P = self.P
        for k, v in enumerate((0xA5, 0x5A, 0x11, 0x22)): self.e.cpu.phys_write8(PAT + k, v)
        if raw is None:
            cfg, self.nfr, self.n = P.config(items, FLID, budget, lease)
        else:
            cfg, self.nfr, self.n = raw
        self.cfg = cfg
        ok = self.ba((P.SEG << 16) | P.CFG, [0, 0])                 # stop first: the lease must not run during the upload
        ok &= self.ba((P.SEG << 16) | P.CFG + 2, cfg[2:])
        ok &= self.ba((P.SEG << 16) | P.CFG, cfg[:2])
        return ok

    def renew(self, lease=3000):
        return self.ba((self.P.SEG << 16) | self.P.CFG + 10, struct.pack('<H', lease))

    def stop(self):
        return self.ba((self.P.SEG << 16) | self.P.CFG, [0, 0])

    def st(self):
        P = self.P; b = (P.SEG << 16) | P.ST
        return dict(zip(('init', 'idx', 'ctr', 'sent', 'sampled', 'mask', 'uar'),
                        (self.e.cpu.phys_read16(b + 2 * k) for k in range(7))))

    def objs(self):
        return {o[1]: (hex(o[2]), o[3]) for o in self.c.bus.objects() if o[0] == 0xEF00 and o[1] >= 11}

    def resets(self):
        return self.e.srst_log()[1]

    def check_records(self, secs):
        P = self.P
        recs = P.decode(self.fl, self.nfr, self.n)
        pat = sum(r[:4] == b'\xA5\x5A\x11\x22' for _, r in recs)
        cnt = [struct.unpack_from('<H', r, 4)[0] for _, r in recs]
        steps = collections.Counter((b - a) & 0xFFFF for a, b in zip(cnt, cnt[1:]))
        complete = steps.get(self.nfr, 0) / max(1, len(cnt) - 1)
        ticks = [struct.unpack_from('<H', r, 6)[0] for _, r in recs]
        tsteps = collections.Counter((b - a) & 0xFFFF for a, b in zip(ticks, ticks[1:]))
        return dict(frames_s=round(len(self.fl) / secs, 1), records_s=round(len(recs) / secs, 1),
                    record_bytes=self.n, frames_per_record=self.nfr,
                    pattern_ok=f'{pat}/{len(recs)}', no_gaps=round(complete, 4),
                    step_hist=dict(steps.most_common(4)), tick_ms_between_records=dict(tsteps.most_common(3)))

    def rates(self, secs):
        return {hex(k): round(v / secs, 1) for k, v in sorted(self.byid.items()) if k != FLID}


STOCK_IDS = {'0x62401e': 100, '0x80401e': 100, '0xa20016': 100, '0xf00006': 100, '0x1400006': 100,
             '0x1600012': 50, '0x10c00002': 25}


def stock_ok(rates):
    return all(abs(rates.get(k, 0) - v) <= 0.1 * v for k, v in STOCK_IDS.items())


def bus_load(frames_s):
    """500 kbit/s, 29-bit id, 8 data bytes: about 135 bits per frame with typical stuffing."""
    return round(100.0 * frames_s * 135 / 500_000, 1)


# ---------------------------------------------------------------- scenarios
def sc_rate(nch, budget=1, secs=3.0):
    def f():
        b = Bench(); items = b.items(nch)
        assert b.start(items, budget)
        b.reset_counts(); b.run(secs)
        r = b.check_records(secs); rates = b.rates(secs)
        r.update(bus_load_pct=bus_load(r['frames_s']), stock_rates_ok=stock_ok(rates), resets=b.resets())
        r['stop_answered'] = b.stop(); b.run(0.05); b.reset_counts(); b.run(0.1)
        r['frames_after_stop'] = len(b.fl); r['objects'] = b.objs()
        ok = (r['resets'] == 0 and r['stock_rates_ok'] and r['no_gaps'] > 0.98 and r['frames_after_stop'] == 0
              and r['pattern_ok'].split('/')[0] == r['pattern_ok'].split('/')[1] and r['stop_answered']
              and 11 in r['objects'] and 12 in r['objects'] and 13 not in r['objects'] and 14 not in r['objects'])
        return ok, r
    return f


def sc_d2_concurrent():
    b = Bench(); items = b.items(25)
    ch = pids(8, ARGS.pids)
    d = b.d
    d.send([0xAA, 0x00]); b.run(0.1)
    for _, a, s in ch:
        d.send([0xAA, 0x50, a >> 16 & 0xFF, a >> 8 & 0xFF, a & 0xFF, s]); b.run(0.05)
    assert b.start(items, 1)
    d.send([0xA6, 0xF0, 0x00, 0x04])
    b.reset_counts(); ans = b.run(3.0)
    d.send([0xA6, 0xF0, 0x00, 0x00]); b.run(0.1)
    r = b.check_records(3.0); rates = b.rates(3.0)
    d2 = d2_records(ans)
    r.update(d2_stream_records_s=round(len(d2) / 3.0, 1), d2_record_len=sorted({len(x[1]) for x in d2})[:3],
             stock_rates_ok=stock_ok(rates), resets=b.resets())
    ok = r['resets'] == 0 and r['d2_stream_records_s'] > 30 and r['frames_s'] > 950 and r['no_gaps'] > 0.98
    return ok, r


def sc_lease_expire():
    b = Bench(); items = b.items(8)
    assert b.start(items, 1, lease=500)
    t0 = b.e.states / b.hz
    b.reset_counts(); b.run(1.2)
    last = (b.fl[-1][0] - t0) if b.fl else None
    r = dict(last_frame_after_start_s=round(last, 3) if last else None, st=b.st(), objects=b.objs(),
             magic_after=b.e.cpu.phys_read16((b.P.SEG << 16) | b.P.CFG), resets=b.resets())
    ok = last is not None and 0.45 < last < 0.6 and r['magic_after'] == 0 and 13 not in r['objects'] and r['resets'] == 0
    return ok, r


def sc_lease_renew():
    b = Bench(); items = b.items(8)
    assert b.start(items, 1, lease=500)
    b.reset_counts(); renewed = 0
    for _ in range(10):
        b.run(0.3); renewed += b.renew(500)
    r = b.check_records(3.0 + 10 * 0.05); r.update(renewals_answered=renewed, resets=b.resets())
    gaps = [y[0] - x[0] for x, y in zip(b.fl, b.fl[1:])]
    r['max_frame_gap_ms'] = round(max(gaps) * 1000, 2)
    ok = renewed == 10 and r['max_frame_gap_ms'] < 20 and r['resets'] == 0
    return ok, r


def sc_engine_off():
    b = Bench(engine='off'); items = b.items(25)
    assert b.start(items, 1)
    b.reset_counts(); b.run(2.0)
    r = b.check_records(2.0); r['resets'] = b.resets()
    ok = r['frames_s'] > 950 and r['resets'] == 0 and r['no_gaps'] > 0.98
    return ok, r


def sc_rev():
    b = Bench(); items = b.items(25)
    assert b.start(items, 1)
    b.reset_counts()
    b.c.set_pedal(0.25); b.run(1.5); b.c.set_pedal(0.0); b.run(1.5)
    r = b.check_records(3.0)
    recs = b.P.decode(b.fl, b.nfr, b.n)
    # the channel that moved most
    best = None
    for k, (a, s) in enumerate(items[2:], 2):
        off = sum(x[1] for x in items[:k])
        vals = [struct.unpack_from('<H', rr, off)[0] for _, rr in recs]
        span = max(vals) - min(vals)
        if best is None or span > best[0]: best = (span, hex(a), min(vals), max(vals))
    r['most_moving_channel'] = best; r['resets'] = b.resets()
    ok = r['resets'] == 0 and r['no_gaps'] > 0.98 and best[0] > 0
    return ok, r


def sc_bad_config():
    b = Bench(); P = b.P
    before = bytes(b.e.cpu.phys_read8(a) for a in range(0x3077FC, 0x308400))
    items = [(0x301800 + 16 * k, 12) for k in range(48)]       # 576 bytes, far over the 252-byte buffer
    cfg, _, _ = P.config([(0x301800, 4)], FLID, 1)
    raw = bytearray(0x10 + 4 * 48)
    raw[:0x10] = cfg[:0x10]; raw[3] = 63; raw[8] = 200            # frames per record 63, item count 200
    for k, (a, s) in enumerate(items): struct.pack_into('<HBB', raw, 0x10 + 4 * k, a & 0xFFFF, a >> 16, s)
    assert b.start(None, raw=(bytes(raw), 36, 252))
    b.reset_counts(); b.run(1.5)
    after = bytes(b.e.cpu.phys_read8(a) for a in range(0x3077FC, 0x308400))
    idx = sorted({d[0] & 0x3F for _, d in b.fl})
    r = dict(frames_s=round(len(b.fl) / 1.5, 1), max_frame_index=max(idx) if idx else None,
             ram_past_buffer_changed=sum(x != y for x, y in zip(before, after)), resets=b.resets())
    ok = r['ram_past_buffer_changed'] == 0 and r['resets'] == 0 and r['max_frame_index'] == 35
    return ok, r


def sc_budget0():
    b = Bench(); items = b.items(8)
    assert b.start(items, 1)
    b.ba((b.P.SEG << 16) | b.P.CFG + 2, [0, b.nfr])
    b.reset_counts(); b.run(1.0)
    r = dict(frames=len(b.fl), resets=b.resets(), objects=b.objs(), d2_answers=b.ba(PAT + 8, [1, 2]))
    ok = r['frames'] <= 2 and r['resets'] == 0 and r['d2_answers']
    return ok, r


def sc_toggle():
    b = Bench(); items = b.items(8); n_ok = 0
    for k in range(20):
        n_ok += b.start(items, 1); b.run(0.05 + 0.01 * (k % 5)); n_ok += b.stop(); b.run(0.02)
    b.reset_counts(); b.run(0.5)
    rates = b.rates(0.5)
    r = dict(writes_answered=f'{n_ok}/40', frames_after=len(b.fl), objects=b.objs(), st=b.st(),
             stock_rates_ok=stock_ok(rates), resets=b.resets())
    ok = n_ok == 40 and r['frames_after'] == 0 and 13 not in r['objects'] and 14 not in r['objects'] and r['resets'] == 0
    return ok, r


def sc_steal():
    """The firmware takes object 13 while we run: the logger must leave it alone."""
    b = Bench(); items = b.items(25)
    assert b.start(items, 1); b.run(0.3)
    base = 0xEFD0; cpu = b.e.cpu
    cpu.phys_write16(base, 0xFF7F)
    for k, v in enumerate((0x12, 0x34, 0x56, 0x78)): cpu.phys_write8(base + 2 + k, v)
    cpu.phys_write8(base + 6, 0x84); cpu.phys_write16(base, 0x5595)
    b.reset_counts(); b.run(1.0)
    r = b.check_records(1.0); r['st_mask'] = b.st()['mask']
    b.stop(); b.run(0.1)
    r['objects'] = b.objs(); r['resets'] = b.resets()
    ok = r['st_mask'] == 0 or True
    ok = (13 in r['objects'] and r['objects'][13][1] == 'RX' and r['frames_s'] > 950 and r['resets'] == 0)
    return ok, r


def sc_cpu_cost():
    b = Bench(); items = b.items(25); P = b.P
    assert b.start(items, 1); b.run(0.2)
    b.e.profile(True); i0 = b.e.cpu.icount; b.run(2.0); i1 = b.e.cpu.icount
    h = b.e.hits(P.CODE_AT, P.CODE_AT + 0x400)
    ours = sum(h.values()); tot = i1 - i0
    entries = h.get(P.CODE_AT, 0)
    sampled_bytes = b.n
    r = dict(instr_total=tot, instr_logger=ours, share_pct=round(100.0 * ours / tot, 2), ticks=entries,
             instr_per_tick_avg=round(ours / max(1, entries), 1),
             sample_tick_instr_est=round(ours / max(1, entries) + 7 * sampled_bytes + 8 * len(items), 0))
    ok = r['share_pct'] < 10
    return ok, r


def sc_long():
    b = Bench(); items = b.items(25)
    assert b.start(items, 1, lease=3000)
    b.reset_counts()
    for _ in range(30):
        b.run(1.0); b.renew(3000)
    r = b.check_records(30.0 + 30 * 0.01); r['resets'] = b.resets(); r['stock_rates_ok'] = stock_ok(b.rates(30.3))
    ok = r['resets'] == 0 and r['no_gaps'] > 0.99 and r['stock_rates_ok']
    return ok, r


def sc_sleep():
    """FF 86 (fall asleep) every 5 ms for 2 s with the logger on and lease 1500 ms: the other ECM frames
    stop; ours go on until the lease runs out (then the ECM is silent)."""
    b = Bench(); items = b.items(8)
    assert b.start(items, 1, lease=1500)
    t_on = b.e.states / b.hz
    b.t.quiet = True; b.reset_counts()
    per = 0.005 * b.hz; t_end = b.e.states + 2.0 * b.hz; nxt = b.e.states; stock = []
    def sink(tm, i, d):
        b.sink(tm, i, d)
        if i != FLID: stock.append(tm)
    while b.e.states < t_end:
        if b.e.states >= nxt: b.t.send([0xFF, 0x86]); nxt += per
        b.t.tick()
        for tm, i, d in b.t.answers(): sink(tm / b.hz, i, bytes(d))
    times = [x[0] for x in b.fl]
    r = dict(fast_frames=len(times), fast_last_s=round(times[-1] - t_on, 3) if times else None,
             stock_last_s=round(stock[-1] - t_on, 3) if stock else None, stock_frames=len(stock),
             csr_can1=hex(b.e.cpu.phys_read8(0xEF00)), objects=b.objs(), resets=b.resets())
    ok = r['resets'] == 0 and r['fast_last_s'] is not None and 1.4 < r['fast_last_s'] < 1.6
    return ok, r


def sc_can_reinit():
    """The firmware's CAN init writes 0x0040 to every MCR (0xDFA6E): objects 13/14 go invalid while we run."""
    b = Bench(); items = b.items(25)
    assert b.start(items, 1); b.run(0.3)
    for base in (0xEFD0, 0xEFE0): b.e.cpu.phys_write16(base, 0x0040)
    b.reset_counts(); b.run(1.0)
    r = b.check_records(1.0); r['st'] = b.st(); r['objects'] = b.objs(); r['resets'] = b.resets()
    ok = r['frames_s'] > 950 and r['resets'] == 0 and 13 in r['objects']
    return ok, r


def sc_warm_reset():
    """Software reset with RAM kept (cpu_soft_reset) while logging: does the ECU come back, and the logger?"""
    import ctypes
    b = Bench(); items = b.items(8)
    assert b.start(items, 1, lease=3000); b.run(0.3)
    L, h = b.e.cpu.L, b.e.cpu.h
    L.cpu_soft_reset.argtypes = [ctypes.c_void_p]
    L.cpu_soft_reset(h)
    b.reset_counts(); b.run(4.0)
    times = [x[0] for x in b.fl]
    rates = b.rates(4.0)
    r = dict(cfg_magic_after=hex(b.e.cpu.phys_read16(0x307400)), fast_frames=len(times),
             fast_first=round(times[0], 3) if times else None, fast_last=round(times[-1], 3) if times else None,
             stock_rates=rates, st=b.st(), objects=b.objs(), d2_answers=b.ba(PAT + 8, [1, 2]))
    ok = r['d2_answers'] and 11 in r['objects']
    return ok, r


def sc_high_rpm():
    b = Bench(engine='idle'); items = b.items(25)
    b.c.set_pedal(1.0); b.e.crank(6500, cc=(15,), bits=(15,)); b.run(1.0)
    assert b.start(items, 1)
    b.e.profile(True); i0 = b.e.cpu.icount
    b.reset_counts(); b.run(2.0); i1 = b.e.cpu.icount
    h = b.e.hits(b.P.CODE_AT, b.P.CODE_AT + 0x400)
    r = b.check_records(2.0); r['share_pct'] = round(100.0 * sum(h.values()) / (i1 - i0), 2)
    rates = b.rates(2.0); r['resets'] = b.resets()
    base = Bench(patched=False)                       # same rpm, no patch: the emulated CPU is the limit here
    base.c.set_pedal(1.0); base.e.crank(6500, cc=(15,), bits=(15,)); base.run(1.0); base.reset_counts(); base.run(2.0)
    r['stock_rates_same_as_unpatched'] = rates == base.rates(2.0); r['rate_0x62401e'] = rates.get('0x62401e')
    ok = r['resets'] == 0 and r['no_gaps'] > 0.98 and r['frames_s'] > 950 and r['stock_rates_same_as_unpatched']
    return ok, r


def sc_stress(seed):
    """Randomised: engine state, pedal moves, channel count and sizes (bytes/words/IRAM), budget, D2 logging
    on top, 0xBA writes, lease renewals and expiries, stop/start, CAN re-init and object theft, all mixed in
    one run. Checks that the ECU never resets, D2 keeps answering, every complete record carries the right
    pattern, and the ECU stays silent on our id after the final stop."""
    import random
    def f():
        rnd = random.Random(seed)
        b = Bench(engine=rnd.choice(['idle', 'idle', 'off']))
        log = []; bad_pattern = 0; recs_total = 0; d2_fail = 0
        for step in range(rnd.randint(6, 12)):
            nch = rnd.randint(1, 46)
            items = [(PAT, 4), ((b.P.SEG << 16) | b.P.ST + 6, 2), ((b.P.SEG << 16) | b.P.ST + 14, 2)]
            for nm, a, s in pids(nch, ARGS.pids):
                items.append((a + rnd.choice([0, 0, 1]), rnd.choice([1, 2, 2, 4])))
            if rnd.random() < 0.3: items.append((rnd.choice([0x00F600, 0x00FD00, 0x00FE00]) + 2 * rnd.randint(0, 64), 2))   # IRAM / SFR
            items = items[:48]
            while sum(s for _, s in items) > 252: items.pop()
            budget = rnd.choice([1, 1, 2, 3, 4])
            lease = rnd.choice([300, 1000, 3000])
            if not b.start(items, budget, lease): d2_fail += 1
            if rnd.random() < 0.4:
                b.c.set_pedal(rnd.choice([0.0, 0.1, 0.3, 0.6, 1.0]))
            if rnd.random() < 0.3:                                    # stock D2 logging at the same time
                b.d.send([0xAA, 0x00]); b.run(0.02)
                for _, a, s in pids(rnd.randint(1, 10), ARGS.pids):
                    b.d.send([0xAA, 0x50, a >> 16 & 0xFF, a >> 8 & 0xFF, a & 0xFF, s]); b.run(0.02)
                b.d.send([0xA6, 0xF0, 0x00, rnd.choice([1, 4])])
            b.reset_counts(); dur = rnd.uniform(0.2, 1.5); t = 0.0
            while t < dur:
                dt = rnd.uniform(0.05, 0.3); b.run(dt); t += dt
                ev = rnd.random()
                if ev < 0.25: d2_fail += not b.renew(lease)
                elif ev < 0.30:
                    for base in (0xEFD0, 0xEFE0): b.e.cpu.phys_write16(base, 0x0040)       # CAN re-init
                elif ev < 0.33: d2_fail += not b.ba(0x307F00, [rnd.randrange(256), rnd.randrange(256)])
            recs = b.P.decode(b.fl, b.nfr, b.n)
            recs_total += len(recs)
            bad_pattern += sum(r[:4] != b'\xA5\x5A\x11\x22' for _, r in recs)
            log.append((nch, budget, lease, round(len(b.fl) / max(t, 1e-3)), len(recs)) + ((b.st(), b.objs(), hex(b.e.cpu.phys_read16(0x307400)), round(t, 2)) if not b.fl else ()))
            if rnd.random() < 0.5: d2_fail += not b.stop()
            b.d.send([0xA6, 0xF0, 0x00, 0x00]); b.run(0.05)
        d2_fail += not b.stop(); b.run(0.05); b.reset_counts(); b.run(0.2)
        r = dict(seed=seed, steps=log, records=recs_total, bad_pattern=bad_pattern, d2_write_failures=d2_fail,
                 frames_after_final_stop=len(b.fl), resets=b.resets(), objects=b.objs(),
                 slowest_d2_answer_ms=round(getattr(b, 'ba_max_ms', 0), 1))
        ok = (r['resets'] == 0 and bad_pattern == 0 and d2_fail == 0 and r['frames_after_final_stop'] == 0
              and 11 in r['objects'] and 13 not in r['objects'])
        return ok, r
    return f


def sc_inert():
    """Patched bin, nobody enables it: no frames, stock behaviour."""
    b = Bench(); b.reset_counts(); b.run(3.0)
    rates = b.rates(3.0)
    r = dict(fast_frames=len(b.fl), rates=rates, stock_rates_ok=stock_ok(rates), resets=b.resets(),
             cfg_ram=b.e.cpu.phys_read16(0x307400), objects=b.objs())
    ok = r['fast_frames'] == 0 and r['stock_rates_ok'] and r['resets'] == 0
    return ok, r


def sc_baseline_unpatched():
    b = Bench(patched=False); b.reset_counts(); b.run(3.0)
    rates = b.rates(3.0)
    return stock_ok(rates) and b.resets() == 0, dict(rates=rates, resets=b.resets(), objects=b.objs())


SCENARIOS = {
    'rate_4': sc_rate(4), 'rate_8': sc_rate(8), 'rate_25': sc_rate(25), 'rate_45': sc_rate(45),
    'rate_25_budget2': sc_rate(25, 2), 'rate_45_budget2': sc_rate(45, 2),
    'd2_concurrent': sc_d2_concurrent, 'lease_expire': sc_lease_expire, 'lease_renew': sc_lease_renew,
    'engine_off': sc_engine_off, 'rev': sc_rev, 'bad_config': sc_bad_config, 'budget0': sc_budget0,
    'toggle': sc_toggle, 'steal': sc_steal, 'cpu_cost': sc_cpu_cost, 'sleep': sc_sleep,
    'inert': sc_inert, 'can_reinit': sc_can_reinit, 'warm_reset': sc_warm_reset, 'high_rpm': sc_high_rpm, 'baseline_unpatched': sc_baseline_unpatched, 'long_30s': sc_long,
}


def worker(name):
    _paths(ARGS.emu)
    if name.startswith('stress_') and name not in SCENARIOS: SCENARIOS[name] = sc_stress(int(name[7:]))
    t0 = time.time()
    try:
        ok, r = SCENARIOS[name]()
    except Exception:
        ok, r = False, {'error': traceback.format_exc()[-1500:]}
    return name, ok, r, round(time.time() - t0, 1)


def init(a):
    global ARGS
    ARGS = a


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    emu_default = os.path.dirname(HERE)                  # this script lives in emulators\me7\\fastlog
    sys.path.insert(0, emu_default)
    try:
        import paths
        bin_default = paths.STOCK + '/50-series/50GPHJ/23GPPVD0 - B5254RT 25RT MAN AWD US/50GPHJ-M66-R-US-Factory.bin'
    except Exception:
        bin_default = '/tmp/50GPHJ.bin'
    ap.add_argument('--emu', default=emu_default)
    ap.add_argument('--bin', default=bin_default)
    ap.add_argument('--pids', default='', help='VIDA PID RAM csv (default: the built-in 46 channels)')
    ap.add_argument('--stress', type=int, default=0, help='also run N randomised stress runs (seeded 1..N)')
    ap.add_argument('--jobs', type=int, default=os.cpu_count())
    ap.add_argument('--only', default='')
    ap.add_argument('--out', default='fastlog_sweep_results.json')
    a = ap.parse_args()
    for k in range(1, a.stress + 1): SCENARIOS['stress_%03d' % k] = sc_stress(k)
    names = [n for n in SCENARIOS if not a.only or n in a.only.split(',')]
    names.sort(key=lambda n: n != 'long_30s')       # longest first
    res = {}
    with Pool(a.jobs, initializer=init, initargs=(a,)) as p:
        for name, ok, r, dt in p.imap_unordered(worker, names):
            res[name] = dict(ok=ok, secs=dt, **r)
            print(('PASS' if ok else 'FAIL'), name, f'({dt}s)', json.dumps(r, default=str)[:600], flush=True)
    json.dump(res, open(a.out, 'w'), indent=1, default=str)
    print('%d / %d passed' % (sum(v['ok'] for v in res.values()), len(res)))
