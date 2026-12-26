"""ctypes binding for sh2acore.dll, the C SH-2A / SH2A-FPU core (SH72543R, the 2 MB Denso ECUs).

CSH2A takes a bus with: flash (bytearray, 2 MB), ram (bytearray, 128 KB at 0xFFF80000) and
_rd(a, n) / _wr(a, n, v) for every other address (sh7254.Bus). The flash and RAM arrays are
shared with the C core by pointer.

Build the DLL with denso\\build_sh2acore.bat. The SH7058 core (sh2core.dll, sh2fast.py) is a
separate DLL and is not changed by this one.
"""
import ctypes, os

_dir = os.path.dirname(os.path.abspath(__file__))
u32, u64 = ctypes.c_uint32, ctypes.c_uint64
NBANK, BANKW = 15, 20


class State(ctypes.Structure):
    _fields_ = [('r', u32 * 16), ('f', u32 * 16),
                ('sr', u32), ('gbr', u32), ('vbr', u32), ('mach', u32), ('macl', u32), ('pr', u32),
                ('pc', u32), ('fpul', u32), ('fpscr', u32),
                ('in_slot', u32), ('slot_', u32), ('slot_pc', u32), ('halted', u32), ('trap', u32),
                ('icount', u64), ('slot_pcrel', u64),
                ('tbr', u32), ('ibnr', u32), ('ibcr', u32), ('last_vec', u32),
                ('bank', (u32 * BANKW) * NBANK),
                ('bank_saves', u64), ('bank_overflows', u64), ('unknown_ops', u64)]


class Maps(ctypes.Structure):
    """sh2acore.c struct Maps: coverage maps for trace_export (arrays owned here)"""
    _fields_ = [(k, ctypes.POINTER(u32)) for k in ('xc', 'fc', 'fpc', 'wc', 'wf', 'wl', 'rc', 'rp', 'rk', 'rv')] + \
               [('cap', u32), ('n', u32), ('lost', u32), ('nskip', u32), ('skip', u32 * 16)]


RD = ctypes.CFUNCTYPE(u32, u32, ctypes.c_int)
WR = ctypes.CFUNCTYPE(None, u32, ctypes.c_int, u32)
_L = None


def lib():
    global _L
    if _L is None:
        L = ctypes.CDLL(os.path.join(_dir, os.environ.get('SH2ACORE_DLL', 'sh2acore.dll')))
        vp = ctypes.c_void_p
        for name, args, res in (('sh_sizeof', [], u32), ('sh_table_errors', [], ctypes.c_int),
                                ('sh_new', [vp, vp, vp, vp], vp), ('sh_free', [vp], None),
                                ('sh_state', [vp], ctypes.POINTER(State)), ('sh_reset', [vp], None),
                                ('sh_step', [vp], None), ('sh_run', [vp, u64], None),
                                ('sh_run_until', [vp, u64, u32], u64),
                                ('sh_interrupt', [vp, u32, u32], ctypes.c_int),
                                ('sh_exception', [vp, u32, u32, ctypes.c_int], None),
                                ('sh_trace', [vp, vp, u32, u32, u32], u32), ('sh_trace_count', [vp], u32),
                                ('sh_reglog', [vp, vp, u32, u32, vp], u32),
                                ('sh_maps', [vp, vp], None), ('sh_maps_sizeof', [], u32),
                                ('sh_ilen', [u32], ctypes.c_int)):
            fn = getattr(L, name); fn.argtypes = args; fn.restype = res
        assert L.sh_sizeof() == ctypes.sizeof(State), 'sh2acore.dll and sh2afast.State differ'
        assert L.sh_maps_sizeof() == ctypes.sizeof(Maps), 'sh2acore.dll and sh2afast.Maps differ'
        assert L.sh_table_errors() == 0, 'sh2acore.dll decode table has overlapping patterns (%d)' % L.sh_table_errors()
        _L = L
    return _L


def _ptr(buf):
    return ctypes.addressof((ctypes.c_char * len(buf)).from_buffer(buf))


class CSH2A:
    _FIELDS = {'sr', 'gbr', 'vbr', 'mach', 'macl', 'pr', 'pc', 'fpul', 'fpscr', 'icount', 'slot_pc',
               'slot_pcrel', 'tbr', 'ibnr', 'ibcr', 'last_vec', 'halted', 'in_slot', 'unknown_ops',
               'bank_saves', 'bank_overflows'}

    def __init__(self, bus):
        L = lib()
        self.__dict__['bus'] = bus
        self.__dict__['cb_errors'] = []
        # with the peripherals in C (sh7254c.CBus) only what they hand over comes here
        bus_rd, bus_wr = getattr(bus, '_c_rd', bus._rd), getattr(bus, '_c_wr', bus._wr)
        def rd(a, n):
            try: return bus_rd(a, n) & ((1 << (8 * n)) - 1)
            except Exception as e: self.cb_errors.append(('rd', a, n, repr(e))); return 0
        def wr(a, n, v):
            try: bus_wr(a, n, v)
            except Exception as e: self.cb_errors.append(('wr', a, n, repr(e)))
        self.__dict__['_cbs'] = (RD(rd), WR(wr))
        h = L.sh_new(_ptr(bus.flash), _ptr(bus.ram), ctypes.cast(self._cbs[0], ctypes.c_void_p),
                     ctypes.cast(self._cbs[1], ctypes.c_void_p))
        self.__dict__['h'] = h
        self.__dict__['s'] = L.sh_state(h).contents
        bus.cpu = self

    def __getattr__(self, k):
        if k in self._FIELDS: return getattr(self.s, k)
        if k == 'r': return self.s.r
        if k == 'f': return self.s.f
        raise AttributeError(k)

    def __setattr__(self, k, v):
        if k in self._FIELDS: setattr(self.s, k, v)
        else: self.__dict__[k] = v

    def reset(self): lib().sh_reset(self.h)
    def step(self): lib().sh_step(self.h)
    def run(self, n): lib().sh_run(self.h, n)
    def run_until(self, n, stop): return lib().sh_run_until(self.h, n, stop)
    def interrupt(self, vec, level): return bool(lib().sh_interrupt(self.h, vec, level))
    def exception(self, vec, ret_pc, imask=-1): lib().sh_exception(self.h, vec, ret_pc, imask)
    def ilen(self, op): return lib().sh_ilen(op)

    def trace_on(self, lo, hi, cap=1 << 20):
        self.__dict__['_tr'] = (u32 * (4 * cap))()
        lib().sh_trace(self.h, ctypes.addressof(self._tr), cap, lo, hi)

    def trace_off(self):
        n = lib().sh_trace(self.h, None, 0, 0, 0)
        b = self.__dict__.pop('_tr', None)
        if b is None: return [], 0
        k = min(n, len(b) // 4)
        return [(b[4*i], b[4*i+1], b[4*i+2] & 0xFF, bool(b[4*i+2] & 0x100), b[4*i+3]) for i in range(k)], n - k

    def reglog_on(self, ranges, cap=1 << 20):
        rng = (u32 * (2 * len(ranges)))(*[x for r in ranges for x in r])
        self.__dict__['_rl'] = (u32 * (37 * cap))()
        self.__dict__['_rng'] = rng
        lib().sh_reglog(self.h, ctypes.addressof(self._rl), cap, len(ranges), ctypes.addressof(rng))

    def reglog_off(self):
        n = lib().sh_reglog(self.h, None, 0, 0, None)
        b = self.__dict__.pop('_rl', None)
        if b is None: return [], 0
        k = min(n, len(b) // 37); out = []
        for i in range(k):
            q = b[37 * i:37 * i + 37]
            out.append((q[0], q[1], tuple(q[2:18]), q[18], tuple(q[19:35]), q[35], q[36]))
        return out, n - k

    def maps_on(self, skip=(), cap=1 << 16):
        FL, RN = 0x200000, 0x20000
        m = Maps()
        arr = {'xc': (u32 * (FL // 2))(), 'fc': (u32 * FL)(), 'fpc': (u32 * FL)(),
               'wc': (u32 * RN)(), 'wf': (u32 * RN)(), 'wl': (u32 * RN)(), 'rc': (u32 * RN)(), 'rp': (u32 * RN)(),
               'rk': (u32 * (3 * cap))(), 'rv': (u32 * (3 * cap))()}
        for k, a in arr.items(): setattr(m, k, ctypes.cast(a, ctypes.POINTER(u32)))
        m.cap = cap; m.nskip = len(skip)
        for i, p in enumerate(skip[:16]): m.skip[i] = p
        self.__dict__['_maps'] = (m, arr)
        lib().sh_maps(self.h, ctypes.addressof(m))

    def maps_off(self):
        lib().sh_maps(self.h, None)
        m, arr = self.__dict__.pop('_maps')
        io = {}
        for h in range(m.cap):
            sd = arr['rk'][3 * h + 2]
            if sd & 0x80000000:
                io[(arr['rk'][3 * h], arr['rk'][3 * h + 1], sd & 0x7FFFFFFF)] = tuple(arr['rv'][3 * h:3 * h + 3])
        out = {k: arr[k] for k in ('xc', 'fc', 'fpc', 'wc', 'wf', 'wl', 'rc', 'rp')}
        out['io'] = io; out['lost'] = m.lost
        return out
