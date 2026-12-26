"""
ctypes binding for ppccore.dll, the C PowerPC core (same behaviour as ppc.PPC).

CPPC takes the same Bus / Regs / me9hw models as the Python core:
  - the RAM/ROM arrays of bus.Bus are shared with the C core by pointer (the Python models and
    dumps see the same memory);
  - every other access calls bus._slow_rd / bus._slow_wr (periph.Regs and the device models);
  - the USIU interrupt controller, PIT and TB-reference registers run natively in C (me9hw's
    Intc / Pit / TbRef objects stay unused in C mode).

Build the DLL with me9\\build_ppccore.bat.
"""
import ctypes, os
import ppc

_dir = os.path.dirname(os.path.abspath(__file__))
u32, u64, s32, s64 = ctypes.c_uint32, ctypes.c_uint64, ctypes.c_int32, ctypes.c_int64


class State(ctypes.Structure):
    _fields_ = [('r', u32 * 32), ('f', u64 * 32),
                ('cr', u32), ('xer', u32), ('lr', u32), ('ctr', u32), ('msr', u32), ('fpscr', u32),
                ('srr0', u32), ('srr1', u32), ('sprg', u32 * 4), ('pc', u32),
                ('icount', u64), ('tb_base', s64), ('tb_div', u32), ('dec_val', u32), ('dec_at', u64),
                ('dec_seen', s32), ('partnum', u32), ('masknum', u32), ('immr_lo', u32),
                ('err', u32), ('err_ins', u32), ('err_pc', u32),
                ('exc_count', u32), ('last_exc_vec', u32), ('last_exc_srr0', u32),
                ('siumcr', u32), ('levels', u32), ('imb', u32), ('simask', u32), ('simask2', u32),
                ('simask3', u32), ('taken', u32),
                ('piscr', u32), ('pitc', u32), ('pit_asserted', u32), ('pit_tick', u32), ('pit_due', s64),
                ('tbscr', u32), ('ref0', u32), ('ref1', u32), ('tb_last', u32), ('tb_asserted', u32),
                ('tb_ticks', u32), ('cb_error', u32), ('stop_req', u32), ('event_at', u64)]


RD = ctypes.CFUNCTYPE(u32, u32, ctypes.c_int)
WR = ctypes.CFUNCTYPE(None, u32, ctypes.c_int, u32)
_L = None


def lib():
    global _L
    if _L is None:
        L = ctypes.CDLL(os.path.join(_dir, os.environ.get('PPCCORE_DLL', 'ppccore.dll')))
        vp = ctypes.c_void_p
        L.cpu_new.restype = vp
        L.cpu_new.argtypes = [vp] * 7 + [u32, u32]
        for name, args, res in (('cpu_free', [vp], None), ('cpu_set_callbacks', [vp, vp, vp], None),
                                ('cpu_run', [vp, u64], ctypes.c_int), ('cpu_trace', [vp], ctypes.POINTER(u32)),
                                ('cpu_tpos', [vp], u32), ('cpu_spr_get', [vp, u32], u32),
                                ('cpu_tb32', [vp], u32), ('cpu_dec', [vp], u32),
                                ('cpu_set_point', [vp, u32, ctypes.c_int, ctypes.c_int], None),
                                ('cpu_tp_buffer', [vp, u32], ctypes.POINTER(u32)), ('cpu_tp_len', [vp], u32),
                                ('cpu_tp_clear', [vp], None), ('cpu_xmap', [vp], ctypes.POINTER(u32)), ('cpu_sizeof', [], u32), ('cpu_chunk_end', [vp], None),
                                ('cpu_wmap', [vp, ctypes.c_int], ctypes.POINTER(u32)),
                                ('cpu_fmap', [vp, ctypes.c_int], ctypes.POINTER(u32)),
                                ('cpu_fmap_skip', [vp, u32], None)):
            fn = getattr(L, name); fn.argtypes = args; fn.restype = res
        _L = L
    return _L


def _ptr(buf):
    return ctypes.addressof((ctypes.c_char * len(buf)).from_buffer(buf))


class _SprView:
    def __init__(self, cpu): self.cpu = cpu
    def get(self, n, d=0): return lib().cpu_spr_get(self.cpu.h, n)
    def __getitem__(self, n): return self.get(n)


E_UNIMPL, E_STOP, E_CB, E_EVENT = 1, 2, 3, 4


class CPPC:
    STATE = {f[0] for f in State._fields_}

    def __init__(self, bus, partnum=0x35, masknum=0x01):
        L = lib()
        assert L.cpu_sizeof() >= ctypes.sizeof(State)
        self.bus = bus
        self._flash = bytearray(bus.flash)                      # C reads its own copy (read-only)
        self._bufs = [self._flash, bus.decram, bus.dptram, bus.calram, bus.cs1, bus.cs2, bus.cs3]
        object.__setattr__(self, 'h', L.cpu_new(*[_ptr(b) for b in self._bufs], partnum, masknum))
        object.__setattr__(self, 's', State.from_address(self.h))
        self._exc = None
        self._rd = RD(self._rd_cb); self._wr = WR(self._wr_cb)
        L.cpu_set_callbacks(self.h, ctypes.cast(self._rd, ctypes.c_void_p), ctypes.cast(self._wr, ctypes.c_void_p))
        self.spr = _SprView(self)
        self.exc_log = []; self.spr_log = {}; self.icache = {}
        self.irq = None; self.sivec = None
        self.tp = None

    # state fields live in the C struct
    def __getattr__(self, k):
        if k in CPPC.STATE: return getattr(object.__getattribute__(self, 's'), k)
        raise AttributeError(k)

    def __setattr__(self, k, v):
        if k in CPPC.STATE: setattr(self.s, k, v)
        else: object.__setattr__(self, k, v)

    def _rd_cb(self, a, n):
        try:
            return self.bus._slow_rd(a, n) & 0xFFFFFFFF
        except BaseException as e:          # noqa: BLE001 - re-raised after cpu_run returns
            self._exc = e; self.s.cb_error = 1; return 0

    def _wr_cb(self, a, n, v):
        try:
            self.bus._slow_wr(a, n, v)
        except BaseException as e:          # noqa: BLE001
            self._exc = e; self.s.cb_error = 1

    def reset(self, ip=False):
        self.s.msr = 0x40 if ip else 0
        self.s.pc = (0xFFF00000 if ip else 0) + 0x100

    def tb(self):
        return (self.s.tb_base + self.s.icount // self.s.tb_div) & 0xFFFFFFFFFFFFFFFF

    def dec(self):
        return lib().cpu_dec(self.h)

    def immr(self):
        return (self.s.partnum << 24) | (self.s.masknum << 16) | self.s.immr_lo

    on_event = None          # callable(): Python models due at event_at (set it; may set event_at)

    def run(self, n, stop=None):
        L = lib(); end = self.s.icount + int(n)
        while True:
            rc = L.cpu_run(self.h, max(0, end - self.s.icount))
            if rc != E_EVENT: break
            self.s.event_at = 0xFFFFFFFFFFFFFFFF
            if self.on_event: self.on_event()
            L.cpu_chunk_end(self.h)
            if self.s.icount >= end: rc = 0; break
        if rc == E_UNIMPL:
            raise ppc.Unimplemented('0x%08X at 0x%X' % (self.s.err_ins, self.s.err_pc))
        if rc == E_CB and self._exc is not None:
            e, self._exc = self._exc, None; self.s.cb_error = 0
            raise e
        return rc

    def trace(self):
        """Last 64 PCs executed, oldest first."""
        L = lib(); t = L.cpu_trace(self.h); p = L.cpu_tpos(self.h)
        return [t[(p + i) & 63] for i in range(64)]

    # trace points (pc, icount at chunk start, r3, lr) and stop points
    def trace_points(self, pcs, cap=1 << 22):
        L = lib()
        self.tp = L.cpu_tp_buffer(self.h, cap)
        for p in pcs: L.cpu_set_point(self.h, p, 0, 1)

    def take_points(self):
        L = lib(); n = L.cpu_tp_len(self.h); b = self.tp
        out = [(b[4 * i], b[4 * i + 1], b[4 * i + 2], b[4 * i + 3]) for i in range(n)]
        L.cpu_tp_clear(self.h)
        return out

    def stop_at(self, pcs):
        for p in pcs: lib().cpu_set_point(self.h, p, 1, 1)

    def state(self):
        s = self.s
        return (tuple(s.r), tuple(s.f), s.cr, s.xer, s.lr, s.ctr, s.msr, s.fpscr, s.srr0, s.srr1,
                tuple(s.sprg), s.pc, s.icount)

    WMAP_N = 0x8000 + 0x40000

    def write_map(self):
        """Enable RAM write tracking (CALRAM + CS1). Returns (count, first_pc, last_pc) arrays,
        index = addr - 0x7F8000 for CALRAM, 0x8000 + addr - 0x800000 for CS1."""
        L = lib()
        return tuple(ctypes.cast(L.cpu_wmap(self.h, k), ctypes.POINTER(u32 * self.WMAP_N)).contents for k in range(3))

    def flash_map(self):
        """Enable flash data-read tracking: (count, last_pc, lr) arrays of 0x200000, index =
        image offset (reads at 0x400000-0x5FFFFF count at offset - 0x400000)."""
        L = lib()
        return tuple(ctypes.cast(L.cpu_fmap(self.h, k), ctypes.POINTER(u32 * 0x200000)).contents for k in range(3))

    def flash_map_skip(self, pcs):
        for p in pcs: lib().cpu_fmap_skip(self.h, p)

    def exec_map(self):
        """Enable the execution map: 0x80000 counts, index = (pc & 0x1FFFFF) // 4."""
        return ctypes.cast(lib().cpu_xmap(self.h), ctypes.POINTER(u32 * 0x80000)).contents

    def read_map(self):
        """Enable RAM read tracking (data loads; same indexing as write_map): (count, last_pc)."""
        L = lib()
        return tuple(ctypes.cast(L.cpu_wmap(self.h, k), ctypes.POINTER(u32 * self.WMAP_N)).contents for k in (3, 4))
