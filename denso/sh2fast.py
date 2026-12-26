"""ctypes binding for sh2core.dll, the C SH-2E core (same behaviour as sh2.SH2).

CSH2 has the same interface as sh2.SH2 (r, f, sr, pc, icount, slot ..., reset, step, run,
interrupt, exception) and takes the same sh7058.Bus:
  - the bus's flash and RAM arrays are shared with the C core by pointer;
  - every other access calls bus._rd / bus._wr (peripheral models, logs, CS1, HCAN area).

Build the DLL with denso\\build_sh2core.bat. lockstep.py checks it against sh2.py.
"""
import ctypes, os

_dir = os.path.dirname(os.path.abspath(__file__))
u32, u64 = ctypes.c_uint32, ctypes.c_uint64


class State(ctypes.Structure):
    _fields_ = [('r', u32 * 16), ('f', u32 * 16),
                ('sr', u32), ('gbr', u32), ('vbr', u32), ('mach', u32), ('macl', u32), ('pr', u32),
                ('pc', u32), ('fpul', u32), ('fpscr', u32),
                ('in_slot', u32), ('slot_', u32), ('slot_pc', u32), ('halted', u32), ('trap', u32),
                ('icount', u64), ('slot_pcrel', u64)]


s64, u8 = ctypes.c_int64, ctypes.c_uint8
NIO = 0x4000                 # counters and stub store from 0xFFFFC000
PORT_LETTERS = 'ABCDEFGHJKL'


class Timed(ctypes.Structure):
    _fields_ = [('t', u64), ('port', u32), ('bit', u32), ('level', u32), ('pad', u32)]


class CanFrame(ctypes.Structure):
    _fields_ = [('id', u32), ('ext', u32), ('len', u32), ('pad', u32), ('data', u8 * 8)]


class OLogE(ctypes.Structure):
    _fields_ = [('t', u64), ('tsr', u32), ('bit', u32), ('deg', ctypes.c_double)]


class HW(ctypes.Structure):
    """sh7058hw.c struct HW: the C peripheral models' state and counters"""
    _fields_ = [('ipr', u32 * 12), ('icr', u32), ('isr', u32),
                ('sar', u32 * 4), ('dar', u32 * 4), ('tcr', u32 * 4), ('chcr', u32 * 4), ('dmaor', u32),
                ('tcsr', u32), ('tcnt', u32), ('rstcsr', u32), ('pad0', u32),
                ('cmstr', u32), ('ccsr', u32 * 2), ('ccnt', u32 * 2), ('ccor', u32 * 2), ('pad1', u32),
                ('smr', u32 * 5), ('brr', u32 * 5), ('scr', u32 * 5), ('tdr', u32 * 5), ('ssr', u32 * 5),
                ('rdr', u32 * 5), ('sdcr', u32 * 5), ('last_tx', u32 * 5), ('sbusy', s64 * 5),
                ('rxq', (u32 * 64) * 5), ('rx_head', u32 * 5), ('rx_tail', u32 * 5),
                ('addr', u32 * 32), ('acsr', u32 * 3), ('acr', u32 * 3), ('abusy', s64 * 3), ('aother', u8 * 0x80),
                ('dr', u32 * 11), ('ior', u32 * 11), ('pother', u32 * 0x30), ('pins', u32 * 11),
                ('ntimed', u32), ('timed_pos', u32), ('timed', Timed * 32), ('timed_at', u64 * 32),
                ('seen_pin', ((u64 * 2) * 16) * 11),
                ('mem', u8 * 0x700), ('acc', u64 * 64), ('wacc', u64), ('cacc', u64 * 2),
                ('now', u64), ('taken', u64 * 256), ('dma_auto', u64 * 4), ('dma_periph', u64 * 4),
                ('wdt_interval', u64), ('wdt_watchdog', u64), ('wdt_bytew', u64), ('cmt_matches', u64 * 2),
                ('ad_trig', u64 * 3), ('cs1_r', u64), ('cs1_w', u64), ('io_r', u64 * NIO), ('io_w', u64 * NIO),
                ('stub', u8 * NIO), ('stubs_on', u32), ('pad2', u32),
                ('cmem', (u8 * 0x800) * 2), ('mcr', u32 * 2), ('irr', u32 * 2), ('imr', u32 * 2), ('txpr', u32 * 2),
                ('txack', u32 * 2), ('aback', u32 * 2), ('rxpr', u32 * 2), ('rfpr', u32 * 2), ('mbimr', u32 * 2),
                ('umsr', u32 * 2), ('cbusy', s64 * 2), ('inflight', ctypes.c_int32 * 2), ('cin', CanFrame * 2),
                ('crx', (CanFrame * 64) * 2), ('crx_head', u32 * 2), ('crx_tail', u32 * 2),
                ('ctx', (CanFrame * 256) * 2), ('ctx_head', u32 * 2), ('ctx_tail', u32 * 2),
                ('cdropped', u64 * 2), ('ctx_lost', u64 * 2),
                # engine wheel (sh7058hw.c; engine.py drives it)
                ('eng_on', u32), ('eng_teeth', u32), ('eng_missing', u32), ('eng_ncam', u32),
                ('eng_route', u32 * 4), ('eng_ncamedge', u32 * 3), ('eng_pad', u32),
                ('eng_rpm', ctypes.c_double), ('eng_deg', ctypes.c_double), ('eng_pclk_hz', ctypes.c_double),
                ('eng_camedge', (ctypes.c_double * 16) * 3), ('eng_level', u32 * 4), ('eng_edges', u64 * 4),
                ('pclk_now', u64), ('nc_until', u64), ('agck', u64), ('agckm', u64), ('agck_last', u64), ('agckm_last', u64),
                ('olog_n', u32), ('olog_pad', u32), ('olog', OLogE * 65536)]


class Maps(ctypes.Structure):
    """sh2core.c struct Maps: coverage maps for trace_export.py (arrays owned here)"""
    _fields_ = [(k, ctypes.POINTER(u32)) for k in ('xc', 'fc', 'fpc', 'wc', 'wf', 'wl', 'rc', 'rp', 'rk', 'rv')] + \
               [('cap', u32), ('n', u32), ('lost', u32), ('nskip', u32), ('skip', u32 * 16)]


RD = ctypes.CFUNCTYPE(u32, u32, ctypes.c_int)
WR = ctypes.CFUNCTYPE(None, u32, ctypes.c_int, u32)
EV = ctypes.CFUNCTYPE(u32, u32, u32, u32)
EV_TX, EV_SYNC, EV_RESET, EV_NMI, EV_AN = 1, 2, 3, 4, 5
_L = None


def lib():
    global _L
    if _L is None:
        L = ctypes.CDLL(os.path.join(_dir, os.environ.get('SH2CORE_DLL', 'sh2core.dll')))
        vp = ctypes.c_void_p
        for name, args, res in (('sh_sizeof', [], u32), ('sh_table_errors', [], ctypes.c_int),
                                ('sh_new', [vp, vp, vp, vp], vp), ('sh_free', [vp], None),
                                ('sh_state', [vp], ctypes.POINTER(State)), ('sh_reset', [vp], None),
                                ('sh_step', [vp], None), ('sh_run', [vp, u64], None),
                                ('sh_run_until', [vp, u64, u32], u64),
                                ('sh_interrupt', [vp, u32, u32], ctypes.c_int),
                                ('sh_exception', [vp, u32, u32, ctypes.c_int], None),
                                ('sh_hw_sizeof', [], u32), ('sh_hw', [vp], ctypes.POINTER(HW)),
                                ('sh_hw_enable', [vp, vp, vp], None), ('sh_hw_peek', [vp, u32, ctypes.POINTER(u32)], ctypes.c_int),
                                ('sh_hw_rx_push', [vp, u32, u32], None), ('sh_run_sys', [vp, u64, u32, u32], None),
                                ('sh_can_push', [vp, u32, u32, u32, u32, ctypes.c_char_p], ctypes.c_int),
                                ('sh_can_pop', [vp, u32, ctypes.POINTER(CanFrame)], ctypes.c_int),
                                ('sh_trace', [vp, vp, u32, u32, u32], u32), ('sh_trace_count', [vp], u32),
                                ('sh_reglog', [vp, vp, u32, u32, vp], u32),
                                ('sh_maps', [vp, vp], None), ('sh_maps_sizeof', [], u32)):
            fn = getattr(L, name); fn.argtypes = args; fn.restype = res
        assert L.sh_sizeof() == ctypes.sizeof(State), 'sh2core.dll and sh2fast.State differ'
        assert L.sh_hw_sizeof() == ctypes.sizeof(HW), 'sh2core.dll and sh2fast.HW differ'
        assert L.sh_maps_sizeof() == ctypes.sizeof(Maps), 'sh2core.dll and sh2fast.Maps differ'
        assert L.sh_table_errors() == 0, 'sh2core.dll decode table has overlapping patterns'
        _L = L
    return _L


def _ptr(buf):
    return ctypes.addressof((ctypes.c_char * len(buf)).from_buffer(buf))


class CSH2:
    _FIELDS = {'sr', 'gbr', 'vbr', 'mach', 'macl', 'pr', 'pc', 'fpul', 'fpscr', 'icount', 'slot_pc', 'slot_pcrel'}

    def __init__(self, bus, hw=False):
        """hw=True: the clocked peripherals (INTC, DMAC, WDT, CMT, SCI, A/D, ATU-II) and the CS1
        RAM run in C (sh7058hw.c) instead of bus's Python models; use run_sys() to run."""
        L = lib()
        self.__dict__['bus'] = bus
        self.__dict__['cb_errors'] = []
        self.__dict__['hw'] = None
        def rd(a, n):
            # with the C peripherals: Board.now for pin reads is the icount at the last
            # peripheral tick, as sh7058.run sets it
            if self.hw is not None: bus.board.now = self.hw.now
            try: return bus._rd(a, n)
            except Exception as e: self.cb_errors.append(('rd', a, n, repr(e))); return 0
        def wr(a, n, v):
            try: bus._wr(a, n, v)
            except Exception as e: self.cb_errors.append(('wr', a, n, repr(e)))
        self.__dict__['_cbs'] = (RD(rd), WR(wr))          # kept alive while the core lives
        h = L.sh_new(_ptr(bus.flash), _ptr(bus.ram), ctypes.cast(self._cbs[0], ctypes.c_void_p),
                     ctypes.cast(self._cbs[1], ctypes.c_void_p))
        self.__dict__['h'] = h
        self.__dict__['s'] = L.sh_state(h).contents
        if hw: self._hw_on()

    def _hw_on(self):
        bus = self.bus; board = bus.board; sci = bus.model_by('SCI')
        def ev(kind, a, b):
            try:
                if kind == EV_TX: sci.tx[a].append(b); return 0
                if kind == EV_SYNC: return board.sci_exchange(a, b)
                if kind == EV_RESET: bus.on_reset('manual' if a else 'power-on'); return 0
                if kind == EV_NMI: return board.nmi
                if kind == EV_AN:
                    v = board.analog[a]; board.seen[('AN%d' % a, v)] += 1; return v
            except Exception as e: self.cb_errors.append(('ev', kind, a, repr(e)))
            return 0
        self.__dict__['_ev'] = EV(ev)
        cs1 = bus.extra[0x00400000]
        lib().sh_hw_enable(self.h, _ptr(cs1), ctypes.cast(self._ev, ctypes.c_void_p))
        hw = self.__dict__['hw'] = lib().sh_hw(self.h).contents
        # the board's port pins and their timed changes move to C (Board.port is no longer called)
        for i, L in enumerate(PORT_LETTERS): hw.pins[i] = board.pins[L] & 0xFFFF
        keep, n = [], 0
        for t, k, v in board.timed:
            if k[0] == 'P' and n < 32:
                hw.timed[n].t = t; hw.timed[n].port = PORT_LETTERS.index(k[1]); hw.timed[n].bit = int(k[2:])
                hw.timed[n].level = v; n += 1
            else: keep.append((t, k, v))
        board.timed = keep; hw.ntimed = n
        self.__dict__['_timed'] = [(hw.timed[i].t, 'P%s%d' % (PORT_LETTERS[hw.timed[i].port], hw.timed[i].bit), hw.timed[i].level) for i in range(n)]
        # registers no model answers stay in C, unless the poll breaker (diagnostic) needs them in Python
        hw.stubs_on = 0 if bus.poll_break else 1

    def run_sys(self, chunks, tick, pclk):
        """chunks x (tick instructions, peripherals by pclk cycles, pending interrupt), all in C"""
        lib().sh_run_sys(self.h, chunks, tick, pclk)

    def can_push(self, ch, ident, ext, data):
        """a CAN frame to the ECU on HCAN channel ch; False if the queue is full"""
        return bool(lib().sh_can_push(self.h, ch, ident, 1 if ext else 0, len(data), bytes(data).ljust(8, b'\0')))

    def can_pop(self, ch):
        """the next frame the ECU sent on channel ch as (id, extended, data), or None"""
        f = CanFrame()
        if not lib().sh_can_pop(self.h, ch, ctypes.byref(f)): return None
        return (f.id, f.ext, bytes(f.data[:f.len]))

    def can_drain(self):
        """move the frames the ECU sent into bus.hcan.tx (the Python model's list)"""
        for ch in range(2):
            while True:
                f = self.can_pop(ch)
                if f is None: break
                self.bus.hcan.tx[ch].append(f)

    def trace_on(self, lo, hi, cap=1 << 20):
        """record every access to [lo, hi) (pc, address, size, write, value) until trace_off"""
        self.__dict__['_tr'] = (u32 * (4 * cap))()
        lib().sh_trace(self.h, ctypes.addressof(self._tr), cap, lo, hi)

    def trace_off(self):
        """stop tracing; the accesses as (pc, address, size, write, value) and how many were lost"""
        n = lib().sh_trace(self.h, None, 0, 0, 0)
        b = self.__dict__.pop('_tr', None)
        if b is None: return [], 0
        k = min(n, len(b) // 4)
        out = [(b[4*i], b[4*i+1], b[4*i+2] & 0xFF, bool(b[4*i+2] & 0x100), b[4*i+3]) for i in range(k)]
        return out, n - k

    def reglog_on(self, ranges, cap=1 << 20):
        """log the registers before each instruction with pc in one of ranges [(lo, hi), ...]"""
        rng = (u32 * (2 * len(ranges)))(*[x for r in ranges for x in r])
        self.__dict__['_rl'] = (u32 * (37 * cap))()
        lib().sh_reglog(self.h, ctypes.addressof(self._rl), cap, len(ranges), ctypes.addressof(rng))

    def reglog_off(self):
        """stop; [(pc, opcode, r[16], fpul, fr[16], sr, trace index)] and how many were lost"""
        n = lib().sh_reglog(self.h, None, 0, 0, None)
        b = self.__dict__.pop('_rl', None)
        if b is None: return [], 0
        k = min(n, len(b) // 37); out = []
        for i in range(k):
            q = b[37 * i:37 * i + 37]
            out.append((q[0], q[1], tuple(q[2:18]), q[18], tuple(q[19:35]), q[35], q[36]))
        return out, n - k

    def maps_on(self, skip=(), cap=1 << 16):
        """count executed halfwords, flash data reads (leaving out reads by a pc in skip), on-chip
        RAM reads / writes and every other access, from now on; maps_off() returns them"""
        F, R = 0x100000, 0xC000 + 0x40000          # on-chip RAM, then 256 KB of CS1
        m = Maps(); keep = {}
        for k, n in (('xc', F // 2), ('fc', F), ('fpc', F), ('wc', R), ('wf', R), ('wl', R), ('rc', R), ('rp', R),
                     ('rk', 3 * cap), ('rv', 3 * cap)):
            keep[k] = (u32 * n)(); setattr(m, k, ctypes.cast(keep[k], ctypes.POINTER(u32)))
        m.cap = cap; m.nskip = len(skip)
        for i, p in enumerate(skip): m.skip[i] = p
        self.__dict__['_maps'] = (m, keep)
        lib().sh_maps(self.h, ctypes.addressof(m))

    def maps_off(self):
        """stop; dict of the arrays (ctypes u32 arrays), 'io' {(pc, addr, size, 'R'/'W'): [count, first, last]}, 'lost'"""
        lib().sh_maps(self.h, None)
        m, keep = self.__dict__.pop('_maps')
        rk, rv = keep['rk'], keep['rv']; io = {}
        for i in range(m.cap):
            k = rk[3 * i + 2]
            if k & 0x80000000: io[(rk[3 * i], rk[3 * i + 1], k & 0xFF, 'W' if k & 0x100 else 'R')] = [rv[3 * i], rv[3 * i + 1], rv[3 * i + 2]]
        out = dict(keep); out['io'] = io; out['lost'] = m.lost
        return out

    def peek(self, a):
        v = u32(); return v.value if lib().sh_hw_peek(self.h, a, ctypes.byref(v)) else None

    def sync_models(self):
        """copy the C peripherals' counters and registers into bus's Python models, for reports"""
        bus, hw = self.bus, self.hw
        intc = bus.intc; intc.ipr = list(hw.ipr)
        intc.taken.clear(); intc.taken.update({v: n for v, n in enumerate(hw.taken) if n})
        cmt = bus.model_by('CMT'); cmt.matches = list(hw.cmt_matches)
        w = bus.wdt.events; w.clear()
        for k, n in (('interval overflow', hw.wdt_interval), ('watchdog overflow', hw.wdt_watchdog),
                     ('byte write ignored', hw.wdt_bytew)):
            if n: w[k] = n
        d = bus.dmac.done; d.clear()
        for c in range(4):
            if hw.dma_auto[c]: d[('auto', c)] = hw.dma_auto[c]
            if hw.dma_periph[c]: d[('peripheral request, not wired', c)] = hw.dma_periph[c]
        atu = bus.model_by('ATU-II')
        for u in range(3):
            if hw.ad_trig[u]: atu.events['A/D%d trigger' % u] = hw.ad_trig[u]
        for k, n in ((('r', 'CS1 external RAM'), hw.cs1_r), (('w', 'CS1 external RAM'), hw.cs1_w)):
            if n: bus.extra_use[k] = n
        hcan = 'peripheral area 0xFFFFC000-0xFFFFE3FF, no model'
        for i in range(NIO):
            a = 0xFFFFC000 + i
            for d, cnt in (('r', hw.io_r[i]), ('w', hw.io_w[i])):
                if not cnt: continue
                if a >= 0xFFFFE400: bus.log[(0, a, 0, d)] = cnt
                else: bus.extra_use[(d, hcan)] += cnt
        # board: pin levels, pin reads, timed pin changes applied
        board = bus.board
        for i, L in enumerate(PORT_LETTERS):
            board.pins[L] = hw.pins[i]
            for b in range(16):
                for lv in (0, 1):
                    if hw.seen_pin[i][b][lv]: board.seen[('P%s%d' % (L, b), lv)] += hw.seen_pin[i][b][lv]
        for t, k, v in self._timed[:hw.timed_pos]: board.seen[('%s set to %d at' % (k, v), t)] += 1
        ports = bus.model_by('ports')
        for i, L in enumerate(PORT_LETTERS): ports.dr[L] = hw.dr[i]; ports.ior[L] = hw.ior[i]
        self.can_drain(); bus.hcan.dropped = list(hw.cdropped)

    def __del__(self):
        h = self.__dict__.get('h')
        if h and _L is not None: _L.sh_free(h)

    # SH2-compatible attributes
    def __getattr__(self, k):
        if k in CSH2._FIELDS: return getattr(self.s, k)
        raise AttributeError(k)

    def __setattr__(self, k, v):
        if k in CSH2._FIELDS: setattr(self.s, k, v)
        else: self.__dict__[k] = v

    r = property(lambda self: self.s.r)
    f = property(lambda self: self.s.f)
    slot = property(lambda self: self.s.slot_ if self.s.in_slot else None)
    halted = property(lambda self: bool(self.s.halted))

    def t(self): return self.s.sr & 1
    def reset(self): lib().sh_reset(self.h)
    def step(self): lib().sh_step(self.h)
    def run(self, n): lib().sh_run(self.h, n)
    def run_until(self, n, stop): return lib().sh_run_until(self.h, n, stop)
    def interrupt(self, vec, level): return bool(lib().sh_interrupt(self.h, vec, level))
    def exception(self, vec, ret_pc, imask=None):
        lib().sh_exception(self.h, vec, ret_pc, -1 if imask is None else imask)
