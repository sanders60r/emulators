"""The SH72543R peripherals in C (sh7254hw.c, inside sh2acore.dll) behind the Python models' names.

CBus is sh7254.Bus with the models' data fields moved into the C struct: every model object of
sh7254.py / atu3.py is still there, with the same attributes, but `bus.atue.crld[n][m]`,
`bus.atub.agckm`, `bus.rcan.mcr` ... read and write the C fields, so plant models, tools and the
server use a CBus as they use a Bus. The C loop (sh_hw_run) does what Chip.run and Bus.tick do in
Python; the flash controller, the RSPI devices, timed pin changes and plant models stay in Python.

The one list of fields is HW_FIELDS in sh7254hw.c (read through sh_hw_field), so there is no second
copy of the layout here. The Python models are the reference: hw_compare.py compares the two.

Differences from a Bus, for tools: bus.log, bus.first, bus.io, board.seen, rcan.tx and the .taken /
.matches counters are views or copies of the C state (write bus.reset_log() instead of
bus.log.clear()); replacing a whole list (`bus.atue.cnt = [...]`) copies its values into the C array; bus.io is a
copy (write registers with bus._wr); C arrays compare by identity (use list(bus.cmt.cor) == [...]);
an exception in a SPI device goes to cpu.cb_errors and reads as 0.
"""
import collections, collections.abc, ctypes, weakref
import periph, sh2afast, atu3
import sh7254

NONE = -(1 << 63)
NRX = 1024
PORTS = 'ABCDEFGHJKL'
EV_SPI, EV_TIMED, EV_PLANT, EV_TXFULL, EV_UNMOD, EV_MEMRD, EV_MEMWR = range(1, 8)
UM_DMA_RS8, UM_DMA_FLOAT, UM_ADC_EXT, UM_ADC_INT = 1, 2, 3, 4
u32, u64, vp = ctypes.c_uint32, ctypes.c_uint64, ctypes.c_void_p
EV = ctypes.CFUNCTYPE(u32, u32, u32, u32, u32)
TYPES = {'q': ctypes.c_int64, 'd': ctypes.c_double, 'B': ctypes.c_uint8}


class LogE(ctypes.Structure):
    _fields_ = [('pc', u32), ('a', u32), ('sd', u32), ('first', u32), ('n', u64)]


_L = None


def lib():
    global _L
    if _L is None:
        L = sh2afast.lib()
        for name, args, res in (('sh_hw_new', [vp, vp, vp], None), ('sh_hw_sizeof', [], u32), ('sh_hw_free', [vp], None), ('sh_hw_field', [u32, vp, vp, vp, vp], ctypes.c_int),
                                ('sh_hw_run', [vp, u64, u32], None), ('sh_hw_rd', [vp, u32, ctypes.c_int], u32),
                                ('sh_hw_wr', [vp, u32, ctypes.c_int, u32], None), ('sh_hw_get', [vp, u32, ctypes.c_int], u32),
                                ('sh_hw_put', [vp, u32, ctypes.c_int, u32], None), ('sh_hw_advance', [vp, u64], None),
                                ('sh_hw_log', [vp, vp], u32), ('sh_hw_log_clear', [vp], None)):
            fn = getattr(L, name); fn.argtypes = args; fn.restype = res
        _L = L
    return _L


def fields(mem):
    """name -> ctypes object on the C struct in the buffer `mem` (which each keeps alive): a scalar (use .value) or a (nested) array"""
    L = lib(); out = {}; i = 0
    name, dims, ty, off = ctypes.c_char_p(), ctypes.c_char_p(), u32(), u32()
    while L.sh_hw_field(i, ctypes.byref(name), ctypes.byref(dims), ctypes.byref(ty), ctypes.byref(off)):
        t = TYPES[chr(ty.value)]
        d = [eval(x, {'__builtins__': {}}, {}) for x in dims.value.decode().replace(' ', '').strip('[]').split('][') if x]
        for n in reversed(d): t = t * n
        out[name.value.decode()] = t.from_buffer(mem, off.value); i += 1
    return out


def fill(arr, v):
    """copy a (nested) Python list into a C array"""
    for i, x in enumerate(v):
        if hasattr(x, '__len__'): fill(arr[i], x)
        else: arr[i] = NONE if x is None else x


class Counts(collections.abc.MutableMapping):
    """a Counter-like view of C counters: keys -> (array, index); zero counts are not in it"""
    def __init__(self, at): self.at = at
    def __getitem__(self, k):
        a, i = self.at.get(k, (None, 0)); return a[i] if a is not None else 0
    def __setitem__(self, k, v): a, i = self.at[k]; a[i] = v
    def __delitem__(self, k): self[k] = 0
    def __iter__(self): return iter([k for k, (a, i) in self.at.items() if a[i]])
    def __len__(self): return sum(1 for a, i in self.at.values() if a[i])
    def __contains__(self, k): return bool(self[k])
    def most_common(self, n=None): return collections.Counter(dict(self)).most_common(n)
    def __repr__(self): return 'Counts(%r)' % dict(self)


class Through(collections.defaultdict):
    """a defaultdict that also hands every change to put(key, value) (value None: key removed)"""
    def __init__(self, factory, put, items):
        super().__init__(factory); self.put = put; self.update(items)
    def __setitem__(self, k, v): super().__setitem__(k, v); self.put(k, v)
    def __delitem__(self, k): super().__delitem__(k); self.put(k, None)
    def update(self, *a, **kw):
        for k, v in dict(*a, **kw).items(): self[k] = v
    def setdefault(self, k, d=None):
        if k not in self: self[k] = d
        return self[k]
    def pop(self, k, *d):
        if k in self: self.put(k, None)
        return super().pop(k, *d)
    def popitem(self): k, v = super().popitem(); self.put(k, None); return k, v
    def clear(self):
        for k in list(self): del self[k]
    def __ior__(self, o): self.update(o); return self


def through(obj, attr, t):
    """obj.attr is the Through t; assigning a new dictionary replaces its contents"""
    def put(self, v): v = dict(v); t.clear(); t.update(v)
    obj.__dict__.pop(attr, None)
    obj.__class__ = type(obj.__class__.__name__, (obj.__class__,), {attr: property(lambda self: t, put)})


class Opt:
    """a C array whose NONE entries read as None"""
    def __init__(self, a): self.a = a
    def __len__(self): return len(self.a)
    def __getitem__(self, i):
        if isinstance(i, slice): return [None if v == NONE else v for v in self.a[i]]
        v = self.a[i]; return None if v == NONE else v
    def __setitem__(self, i, v): self.a[i] = NONE if v is None else v
    def __iter__(self): return iter(self[:])
    def __repr__(self): return repr(self[:])
    def __eq__(self, o): return self[:] == list(o)


class RxQ:
    """rcan.rx[ch]: the frames waiting to go to the ECU, (id, extended, data), in the C ring"""
    def __init__(self, F, k): self.F, self.k = F, k
    def __len__(self): return self.F['crx_t'][self.k] - self.F['crx_h'][self.k]
    def __getitem__(self, i):
        n = len(self)
        if i < 0: i += n
        if not 0 <= i < n: raise IndexError(i)
        j = (self.F['crx_h'][self.k] + i) % NRX; q = self.F['crx'][self.k][j]
        return (q[0], q[1], bytes(self.F['crx_d'][self.k][j][:q[2]]))
    def __iter__(self): return iter([self[i] for i in range(len(self))])
    def append(self, f):
        if len(self) >= NRX: raise OverflowError('more than %d CAN frames waiting' % NRX)
        ident, ext, data = f; data = bytes(data)
        if len(data) > 8: raise ValueError('CAN frame data longer than 8 bytes')
        t = self.F['crx_t'][self.k]; j = t % NRX; q = self.F['crx'][self.k][j]
        q[0], q[1], q[2] = ident, int(ext), len(data)
        self.F['crx_d'][self.k][j][:] = list(data.ljust(8, b'\0'))
        self.F['crx_t'][self.k] = t + 1
    def extend(self, fs):
        for f in fs: self.append(f)
    def popleft(self):
        f = self[0]; self.F['crx_h'][self.k] += 1; return f
    def clear(self): self.F['crx_h'][self.k] = self.F['crx_t'][self.k]


def scalar(name, conv=None, none=False):
    """a property on the C scalar field `name`"""
    def get(self):
        v = self._F[name].value
        return None if none and v == NONE else conv(v) if conv else v
    def put(self, v): self._F[name].value = NONE if v is None else v
    return property(get, put)


BOOL = {'atub_b0_cmp', 'atub_b6_cmp'}
OPT = {'atub_ev_t', 'adc_busy', 'rspi_tx'}


def bind(obj, prefix, F, extra=None, keep=()):
    """move obj's data fields prefix_* into the C struct (with the values they have now)"""
    ns = dict(extra or {}); arrays = {}
    for name, f in F.items():
        if not name.startswith(prefix + '_'): continue
        attr = name[len(prefix) + 1:]
        if attr in keep: continue
        v = getattr(obj, attr)
        if isinstance(f, ctypes.Array):
            fill(f, v); w = Opt(f) if name in OPT else f; arrays[attr] = w
            ns[attr] = property(lambda self, w=w: w, lambda self, v, f=f: fill(f, v))
        else:
            f.value = NONE if v is None else v
            ns[attr] = scalar(name, bool if name in BOOL else None, name in OPT)
        del obj.__dict__[attr]
    obj.__dict__['_F'] = F
    obj.__class__ = type(obj.__class__.__name__, (obj.__class__,), ns)


class CBus(sh7254.Bus):
    """call attach(cpu) once the CPU exists"""
    def attach(self, cpu):
        L = self.L = lib(); self.h = cpu.h; self._err = cpu.cb_errors
        self._ev_cb = EV(self._ev)
        mem = (ctypes.c_uint64 * (L.sh_hw_sizeof() // 8 + 1))()
        L.sh_hw_new(cpu.h, ctypes.cast(self._ev_cb, vp), ctypes.addressof(mem))
        weakref.finalize(mem, L.sh_hw_free, cpu.h).atexit = False
        F = self.F = fields(mem)
        bus = self; self._raised = None
        if '_seen' in self.board.__dict__: raise ValueError('this Board already belongs to another chip')
        F['timed_next'].value = 1 << 62; F['plant_left'].value = -1
        for v, (n, sh) in sh7254.VEC_IPR.items(): F['vec_ipr'][v][0] = n; F['vec_ipr'][v][1] = sh

        def counts(name, keys):
            """view of array `name` with key -> index path"""
            at = {}
            for k in keys:
                a = F[name]; ix = k if isinstance(k, tuple) else (k,)
                for i in ix[:-1]: a = a[i]
                at[k] = (a, ix[-1])
            return Counts(at)
        bind(self.intc, 'intc', F); self.intc.taken = counts('taken', range(512))
        bind(self.cmt, 'cmt', F); bind(self.wdt, 'wdt', F); self.wdt.writes = counts('wdtw', range(4))
        bind(self.atu, 'atu', F); bind(self.atua, 'atua', F); bind(self.atub, 'atub', F)
        bind(self.atuc, 'atuc', F)
        self.atuc.matches = counts('cmatch', [(n, m) for n in range(5) for m in range(4)])
        self.atuc.captures = counts('ccap', [(n, m) for n in range(5) for m in range(4)])
        bind(self.atud, 'atud', F); bind(self.atue, 'atue', F); bind(self.atug, 'atug', F)
        bind(self.dmac, 'dmac', F)
        # timer F: its inputs are a dictionary, channel -> (Hz, duty)
        bind(self.atuf, 'atuf', F)
        def pwm(n, v):
            if v is not None: F['pwm_hz'][n], F['pwm_duty'][n] = v
            F['pwm_on'][n] = v is not None
        through(self.atuf, 'pwm', Through(None, pwm, self.atuf.pwm))
        self.atuf.__class__.next = property(lambda s: {n: F['fnext'][n] for n in range(20) if F['fnext_on'][n]})
        del self.atuf.__dict__['next']
        # RSPI: the kept registers by address, .done as (icount, word)
        self.rspi.__dict__.pop('keep')
        offs = (0, 1, 2, 8, 9, 0xA, 0xC, 0xD, 0xE) + tuple(0x10 + 2 * i for i in range(8))
        bind(self.rspi, 'rspi', F, dict(
            done=property(lambda s: [None if F['rdone_t'][n] == NONE else (F['rdone_t'][n], F['rdone_v'][n]) for n in range(3)], lambda s, v: None),
            keep=property(lambda s: {0xFFFFB000 + 0x800 * n + o: F['rkeep'][n][i] for n in range(3) for i, o in enumerate(offs)})))
        self.rspi.__dict__.pop('done', None)
        for n in range(3): F['rdone_t'][n] = NONE
        # ADC
        self.adc.__dict__.pop('keep')
        ak = [(0xFFFFE800, (4, 6, 8, 0xA, 0xC, 0x1C, 0x1E)), (0xFFFFEC00, (0x10, 0x12, 0x14, 0x16, 0x18, 0x1C, 0x1E))]
        adr = [F['adc_adr'][0], (ctypes.c_int64 * 10).from_buffer(F['adc_adr'][1])]
        bind(self.adc, 'adc', F, dict(
            keep=property(lambda s: {b + o: F['akeep'][u][i] for u, (b, os_) in enumerate(ak) for i, o in enumerate(os_)})), keep=('adr',))
        self.adc.adr = adr
        # RCAN
        rx = [RxQ(F, 0), RxQ(F, 1)]; self._tx = [[], []]
        def infl(s):
            out = []
            for k in range(2):
                f = F['cinfl'][k]; q = F['cin'][k]
                out.append(None if f == NONE else (q[0], q[1], bytes(F['cin_d'][k][:q[2]])) if f == 99 else f)
            return out
        for k in ('rx', 'tx', 'inflight'): self.rcan.__dict__.pop(k)
        F['cinfl'][0] = F['cinfl'][1] = NONE
        bind(self.rcan, 'rcan', F, dict(rx=property(lambda s: rx), tx=property(lambda s: bus._drain()), inflight=property(infl)), keep=('mem',))
        self.rcan.mem = [F['rcan_mem'][0], F['rcan_mem'][1]]
        # the wheel
        self.engine.__class__ = CEngine
        w = self.engine.wheel
        for k in ('rpm', 'deg', 't', 'i'):
            v = w.__dict__.pop(k); F['wheel_' + k].value = v
        w.edges_seen = counts('wseen', range(64)); w._F = F; w.__class__ = CWheel; w._load()
        for i in range(64): F['wroute'][i] = -1
        def route(s, n): F['wroute'][s] = -1 if n is None else n
        through(self.engine, 'route', Through(None, route, self.engine.route))
        # the board: analog inputs, pin levels, pin reads
        b = self.board
        def an(k, v):
            if 0 <= k < 64: F['analog'][k] = v or 0
        def pin(k, v):
            if k in PORTS: F['pins'][PORTS.index(k)] = v or 0
        an_, pin_ = Through(int, an, b.analog), Through(int, pin, b.pins)
        b.__dict__['_seen'] = b.__dict__.pop('seen'); b.__dict__['_F'] = F
        b.__class__ = type('CBoard', (b.__class__,), dict(seen=property(_seen), now=scalar('board_now')))
        through(b, 'analog', an_); through(b, 'pins', pin_)
        F['board_now'].value = b.__dict__.pop('now')
        self.io_far = {}

    # -- what the C side asks for
    def _ev(self, kind, a, b, v):
        try:
            if kind == EV_PLANT:
                try:
                    if self._raised is None:
                        for p in self.plants: p.tick(a)
                except Exception as e: self._raised = e          # leaves run() once the C loop is back
                self._plan(); self._timed(); return 0
            if kind == EV_SPI:
                r = self.rspi; f = getattr(self.board, 'spi_dev', {}).get(a)
                back = f(b) if f else 0
                if not f: self.board._seen[('RSPI%s no device, read' % 'ABC'[a], 0)] += 1
                r.log[a].append((b, back)); r.count[a] += 1
                return back & 0xFFFF
            if kind == EV_TIMED: self.board.port('A', 0); self._timed(); return 0
            if kind == EV_TXFULL: self._drain(); return 0
            if kind == EV_MEMRD:
                if self.fcu.handles(a): return self.fcu.mem_rd(a, b)
                return int.from_bytes(bytes(self.io_far.get(a + i, 0) for i in range(b)), 'big')
            if kind == EV_MEMWR:
                if self.fcu.handles(a): self.fcu.mem_wr(a, b, v); return 0
                for i, x in enumerate((v & ((1 << 8 * b) - 1)).to_bytes(b, 'big')): self.io_far[a + i] = x
                return 0
            if kind == EV_UNMOD:
                if a == UM_DMA_RS8: self.dmac.unmodelled[('DMA%d extension resource selector' % b, v)] += 1
                elif a == UM_DMA_FLOAT: self.dmac.unmodelled[('DMA%d integer to float' % b, v)] += 1
                elif a == UM_ADC_EXT: self.adc.unmodelled[('ADC%s external trigger' % 'AB'[b], v)] += 1
                elif a == UM_ADC_INT: self.adc.unmodelled[('interrupt conversion reg %X' % b, v)] += 1
        except Exception as e: self._err.append(('ev', kind, a, repr(e)))
        return 0

    def _c_rd(self, a, n):
        """the core's callback: flash controller registers, and everything below 0xFFF00000"""
        return self.fcu.rd(a, n) if a >= 0xFFF00000 else super()._rd(a, n)

    def _c_wr(self, a, n, v):
        if a >= 0xFFF00000: self.fcu.wr(a, n, v)
        else: super()._wr(a, n, v)

    def _rd(self, a, n):
        """an access as the CPU makes it (logged), for tools"""
        return self._call(self.L.sh_hw_rd, a, n) if a >= 0xFFF00000 else super()._rd(a, n)

    def _wr(self, a, n, v):
        if a >= 0xFFF00000: self._call(self.L.sh_hw_wr, a, n, v)
        else: super()._wr(a, n, v)

    def _call(self, fn, *args):
        self._timed(); return fn(self.h, *args)

    def mem_rd(self, a, n): return self._call(self.L.sh_hw_get, a, n)
    def mem_wr(self, a, n, v): self._call(self.L.sh_hw_put, a, n, v & 0xFFFFFFFF)

    def tick(self, pclk): raise NotImplementedError('the C peripherals tick inside Chip.run')

    def _drain(self):
        """frames the ECU sent, from the C queue into rcan.tx's lists"""
        F = self.F
        for k in range(2):
            n = F['ctx_n'][k]
            if n:
                q, d = F['ctx'][k], F['ctx_d'][k]
                for i in range(n): f = q[i]; self._tx[k].append((f[0], f[1], bytes(d[i][:f[2]])))
                F['ctx_n'][k] = 0
        return self._tx

    def _timed(self):
        t = self.board.timed; self.F['timed_next'].value = t[0][0] if t else 1 << 62

    def _plan(self):
        """peripheral cycles until a plant model does something (lumped: it only adds them up in .acc
        until .per); 0: tick it every slice, -1: no plant models"""
        ps = self.plants
        self.F['plant_left'].value = -1 if not ps else min(
            p.per - p.acc if getattr(p, 'lumped', False) else 0 for p in ps)

    def run(self, n, chunk):
        if n <= 0: return
        self._plan()
        self._call(self.L.sh_hw_run, n, chunk)
        pend = self.F['plant_pend'].value
        if pend:                         # not enough for a plant step: kept in the models' own .acc
            self.F['plant_pend'].value = 0
            if self._raised is None:
                for p in self.plants: p.tick(pend)
        if self._raised is not None: e, self._raised = self._raised, None; raise e

    # -- records for reports, copies of the C state
    def _log(self):
        p = ctypes.POINTER(LogE)(); n = self.L.sh_hw_log(self.h, ctypes.byref(p))
        return [(e.pc, e.a, e.sd & 0xFF, 'w' if e.sd & 0x100 else 'r', e.n, e.first) for e in p[:n] if e.n] if n else []
    log = property(lambda self: collections.Counter({e[:4]: e[4] for e in self._log()}), lambda self, v: None)     # (Bus.__init__ sets an empty one)
    first = property(lambda self: {e[:4]: e[5] for e in self._log()}, lambda self, v: None)
    def reset_log(self): self.L.sh_hw_log_clear(self.h)

    def _io(self):
        s, d = bytes(self.F['io_set']), bytes(self.F['io']); out = dict(self.io_far); i = s.find(1)
        while i >= 0: out[0xFFF00000 + i] = d[i]; i = s.find(1, i + 1)
        return out
    io = property(_io, lambda self, v: None)


def _seen(self):
    """Board.seen: the pin reads counted in C, with what Python counts"""
    sp = self._F['seen_pin']
    for i, p in enumerate(PORTS):
        for b in range(16):
            for lv in (0, 1):
                if sp[i][b][lv]: self._seen[('P%s%d' % (p, b), lv)] += sp[i][b][lv]; sp[i][b][lv] = 0
    return self._seen


class CWheel(atu3.Wheel):
    rpm, deg, t, i = (scalar('wheel_' + k) for k in ('rpm', 'deg', 't', 'i'))

    def _build(self): super()._build(); self._load()

    def _load(self):
        F = self._F; n = len(self.ev)
        if n > len(F['wang']): raise ValueError('too many wheel edges')
        F['wn'].value = n
        for i, (a, s, r) in enumerate(self.ev): F['wang'][i] = a; F['wsig'][i] = s; F['wrise'][i] = r


class CEngine(atu3.Engine):
    def advance(self, now): self.bus.L.sh_hw_advance(self.bus.h, now)
