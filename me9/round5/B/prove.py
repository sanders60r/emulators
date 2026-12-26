"""Round 5 / B: prove XDF axis conversions by running the ECU's own lookup calls on the bench.

For each XDF map / curve (and the axes it uses), in its program image:
 1. static: every call into the lookup library whose argument block (straight-line code in front
    of the bl) forms a pointer into the object (sites.py); the routine's input registers, stop
    points after each axis search and breakpoint load kind (routine.py).
 2. run (rb.py, C core, program booted 0.5 s key-on, interrupts masked, no overrides):
    a. read map: the call is run once and the flash bytes read by each axis segment of the routine
       tell which XDF part is axis 0 / axis 1 / the values (so the orientation is the code's).
    b. unit grid: the RAM variable that the block loads into the axis input register is written
       with each raw breakpoint (and the midpoints); the routine's position (idx<<16 | frac) is
       read at the stop after that axis search. All exact -> the axis is in the variable's raw
       units, so its conversion is the variable's (channel_scaling_2026-12-17.csv, proven only).
    c. type grid: the call is stopped at the bl, the object is copied to scratch RAM with this
       axis replaced by a synthetic one that is monotonic only as signed (or only as unsigned)
       values, the pointers are moved there and the input register is set to each synthetic
       breakpoint: the interpretation whose positions all come out exact is the routine's.
    python prove.py PROG XDF NAME[,NAME..] [--csv out] """
import sys, os, csv, struct, argparse, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rb, sites, routine, explore, xdfcheck

CHAN = r'D:\Foundation\emulators\me9\out\channel_scaling_2026-12-17.csv'
TYPES = {'u8': (8, False), 's8': (8, True), 'u16': (16, False), 's16': (16, True)}


def channels(prog):
    out = {}
    for r in csv.DictReader(open(CHAN)):
        if r['program'] != prog or r['verdict'] != 'proven': continue
        a = int(r['address'], 16)
        if not (0x7F8000 <= a < 0x840000): continue
        m = re.match(r'(byte|word|long) x (\S+) ([+-]\S+)', r['file_conv'])
        if not m: continue
        out[a] = dict(name=r['name'], bits={'byte': 8, 'word': 16, 'long': 32}[m.group(1)],
                      fac=float(m.group(2)), off=float(m.group(3)), signed=r['file_signed'] == 'True')
    return out


def trace_input(flash, start, call, reg, r2, r13):
    """Follow the input register back through the argument block: ('ram', addr, width, ext) or ('reg', n, note)."""
    R, loads = sites.block_regs(flash, start, call, r2, r13)
    lmap = {pc: (m, rd, ea) for pc, m, rd, ea in loads}
    ins = list(sites.MD.disasm(flash[start:call], start))
    want = int(reg[1:]); ext = None
    for i in reversed(ins):
        o = i.op_str.replace(' ', '').split(',')
        if not o or o[0] != 'r%d' % want or i.mnemonic.startswith('st') or i.mnemonic.startswith('cmp'): continue
        m = i.mnemonic
        if m in ('extsb', 'extsh'): ext = m; want = int(o[1][1:]); continue
        if m in ('addi', 'mr') and (m == 'mr' or o[2] == '0'): want = int(o[1][1:]); continue
        if i.address in lmap and lmap[i.address][2] is not None and m in ('lbz', 'lhz', 'lha', 'lwz'):
            ea = lmap[i.address][2]
            # written by the block itself before the load (a loop index): feed the register instead
            for j in ins:
                if j.address >= i.address: break
                jo = j.op_str.replace(' ', '').split(',')
                if j.mnemonic in ('stb', 'sth', 'stw') and len(jo) == 2 and jo[1].endswith('(r13)'):
                    if (r13 + int(jo[1].split('(')[0], 0)) & 0xFFFFFFFF == ea:
                        return ('reg', int(reg[1:]), 'RAM 0x%X is set by the block itself at %X (loop index)' % (ea, j.address))
            return ('ram', ea, {'lbz': 8, 'lhz': 16, 'lha': 16, 'lwz': 32}[m], ext or ('lha' if m == 'lha' else None), i.address)
        return ('reg', want, '%X: %s %s' % (i.address, m, i.op_str))
    return ('reg', want, 'live-in')


def raw_axis(flash, addr, n, t):
    bits, sg = TYPES[t]
    fmt = {8: 'b', 16: 'h'}[bits]
    return list(struct.unpack_from('>%d%s' % (n, fmt if sg else fmt.upper()), flash, addr))


class Prover:
    def __init__(self, prog):
        self.B = rb.Bench(prog); self.prog = prog
        self.flash = self.B.flash
        self.chan = channels(prog)
        self.fm = self.B.cpu.flash_map()

    def run_pos(self, s, c, d, k, ram=(), regs_at_call=None, reloc=None):
        """Run from block start s; optional stop at the call c to change registers; return the
        position register after axis k."""
        B = self.B; cpu = B.cpu
        stop, preg = d['posstop'][k]
        if regs_at_call is None and reloc is None:
            r = B.call(s, regs=self.preset, ram=ram, stops=[stop])
            if r['pc'] != stop: return None
            return r['r'][preg]
        r = B.call(s, regs=self.preset, ram=ram, stops=[c])
        if r['pc'] != c: return None
        if reloc:
            lo, hi, delta = reloc
            for i in range(3, 32):
                v = cpu.r[i]
                for base in (0, 0x400000):
                    if lo + base <= v < hi + base: cpu.r[i] = rb.SCRATCH + (v - base - lo)
        for kk, v in (regs_at_call or {}).items(): cpu.r[kk] = v & 0xFFFFFFFF
        cpu.stop_at([stop])
        n0 = cpu.icount
        while True:
            try:
                rc = cpu.run(20000)
            except Exception:
                break
            if rc == 2: break
            if cpu.icount - n0 > 200000: break
        rb.enginerun_clear(cpu, stop)
        if cpu.pc != stop: return None
        return cpu.r[preg]

    def segments(self, s, c, d, info):
        """Which XDF part each axis segment / the value part of the routine reads (flash read map)."""
        cnt, pc, lr = self.fm
        lo = min(p['addr'] for p in info.values()) - 8
        hi = max(p['addr'] + p['n'] * p['bits'] // 8 for p in info.values()) + 8
        for a in range(lo, hi): cnt[a] = 0
        self.B.call(s, regs=self.preset, stops=[c + 4])
        e = d['entry']; ps = [p for p, _ in d['posstop']]
        seg = {}
        for k, p in info.items():
            for a in range(p['addr'], p['addr'] + p['n'] * p['bits'] // 8):
                if not cnt[a]: continue
                q = pc[a]
                if d['inner'] and d['inner'] <= q < d['inner'] + 0x80: tag = 'z'
                else:
                    tag = None
                    for j, st in enumerate(ps):
                        if q < st: tag = 'ax%d' % j; break
                    if tag is None: tag = 'z'
                seg.setdefault(k, set()).add(tag)
        return seg


SYN = {'s8': [-96, 96], 's16': [-24000, 24000], 'u8': [16, 240], 'u16': [4000, 60000]}


def synth(t, n):
    lo, hi = SYN[t]
    if n == 1: return [lo]
    return [round(lo + (hi - lo) * i / (n - 1)) for i in range(n)]


def pack(vals, bits):
    return b''.join(struct.pack('>B' if bits == 8 else '>H', v & ((1 << bits) - 1)) for v in vals)


def expect_pos(bps, x):
    """Bosch search result for input x on (monotonic) breakpoints: idx<<16 | frac (clamped)."""
    if x <= bps[0]: return 0
    if x >= bps[-1]: return (len(bps) - 1) << 16
    i = max(j for j in range(len(bps) - 1) if bps[j] <= x)
    if bps[i] == x: return i << 16
    return (i << 16) + (((x - bps[i]) << 16) // (bps[i + 1] - bps[i]))


def split_wrong(text):
    out = {}
    for seg in text.split('; '):
        m = re.match(r'(value|x axis|y axis)', seg)
        k = {'value': 'z', 'x axis': 'x', 'y axis': 'y'}.get(m.group(1)) if m else None
        if k: out[k] = out.get(k, '') + seg
    return out


def cur_desc(p):
    l = xdfcheck.lin_of(p['eq'])
    return '%s%d %s' % ('s' if p['signed'] else 'u', p['bits'], p['eq']), l


def eqs(fac, off):
    return 'X*%.10g%+.10g' % (fac, off) if off else 'X*%.10g' % fac


class Prover2(Prover):
    def type_grid(self, s, c, d, k, info, part):
        """Synthetic axis test: which interpretation (signed / unsigned) gives exact positions.
        The synthetic axis has the XDF's count and the width the routine loads; if neither
        interpretation is exact the XDF part does not line up with the axis the routine searches."""
        p = dict(info[part]); p['bits'] = TYPES[d['axtype'][k]][0]
        lo = min(q['addr'] for q in info.values()) - 8
        hi = max(q['addr'] + q['n'] * q['bits'] // 8 for q in info.values()) + 8
        res = {}
        for t in (('s8', 'u8') if p['bits'] == 8 else ('s16', 'u16')):
            bps = synth(t, p['n'])
            img = bytearray(self.flash[lo:hi])
            o = p['addr'] - lo
            img[o:o + p['n'] * p['bits'] // 8] = pack(bps, p['bits'])
            if len(img) < o + p['n'] * p['bits'] // 8 + 8: img += bytes(o + p['n'] * p['bits'] // 8 + 8 - len(img))
            self.B.wbytes(rb.SCRATCH, img)
            ok = 0; tot = 0
            pts = bps + [(bps[i] + bps[i + 1]) // 2 for i in range(len(bps) - 1)]
            for x in pts:
                got = self.run_pos(s, c, d, k, regs_at_call={int(d['inputs'][k][1:]): x}, reloc=(lo, lo + len(img), 0))
                tot += 1; ok += got == expect_pos(bps, x)
            res[t] = (ok, tot)
        return res

    def unit_grid(self, s, c, d, k, info, part, t, inp):
        p = info[part]
        bps = raw_axis(self.flash, p['addr'], p['n'], t)
        _, addr, width, ext, _pc = inp
        ok = tot = 0; bad = []
        pts = []
        for i, b in enumerate(bps):
            pts.append(b)
            if i + 1 < len(bps) and bps[i + 1] > b + 1: pts.append((b + bps[i + 1]) // 2)
        for x in pts:
            got = self.run_pos(s, c, d, k, ram=[(addr, width // 8, x)])
            e = expect_pos(bps, x); tot += 1
            if got == e: ok += 1
            else: bad.append((x, got, e))
        return ok, tot, bad, bps

    def consumer(self, s, c):
        """What the code right after the call does with the result: a float divide / multiply by a
        constant (run to it and read the FPR), or a store of r3 to RAM."""
        ins = list(sites.MD.disasm(self.flash[c + 4:c + 4 + 4 * 24], c + 4))
        for j, i in enumerate(ins):
            o = i.op_str.replace(' ', '').split(',')
            if i.mnemonic in ('stb', 'sth', 'stw') and o[0] == 'r3' and '(r13)' in o[1] and j < 3:
                off = int(o[1].split('(')[0], 0)
                return ('store', (self.B.r13 + off) & 0xFFFFFFFF, {'stb': 8, 'sth': 16, 'stw': 32}[i.mnemonic])
            if i.mnemonic in ('fdiv', 'fmul', 'fdivs', 'fmuls'):
                # the result must reach this instruction as stw r3 / lfd fN / fsub fN,fN,fMagic
                pre = ins[:j]; chain = None
                st = [x for x in pre if x.mnemonic == 'stw' and x.op_str.startswith('r3,')]
                ld = [x for x in pre if x.mnemonic == 'lfd']
                if st and ld:
                    fn = ld[0].op_str.split(',')[0].strip()
                    sub = [x for x in pre if x.mnemonic == 'fsub' and x.op_str.replace(' ', '').startswith('%s,%s' % (fn, fn))]
                    if sub: chain = fn
                if chain is None or chain not in o[1:]: return ('float?', i.address, i.mnemonic)
                other = [r for r in o[1:] if r != chain][0]
                r = self.B.call(s, regs=self.preset, stops=[i.address])
                if r['pc'] != i.address: return None
                cval = struct.unpack('>d', struct.pack('>Q', self.B.cpu.f[int(other[1:])]))[0]
                if i.mnemonic.startswith('fdiv') and o[2] == other: fac = 1.0 / cval
                elif i.mnemonic.startswith('fmul'): fac = cval
                else: return ('float?', i.address, i.mnemonic)
                return ('float', i.address, i.mnemonic, other, cval, fac, '%X stw r3 / %X lfd / fsub magic' % (st[0].address, ld[0].address))
            if i.mnemonic in ('bl', 'blr', 'b'): break
        return None


def exec_start(flash, start, c, r2, r13):
    """Execution starts after the last conditional branch in the argument block; the pointer
    registers the static walk knows at that point are preset."""
    s = start
    for i in sites.MD.disasm(flash[start:c], start):
        if i.mnemonic.startswith('b') and i.mnemonic not in ('bl',): s = i.address + 4
    if s == start: return s, {}
    R, _ = sites.block_regs(flash, start, s, r2, r13)
    return s, {k: v for k, v in R.items() if k not in (1, 2, 13)}


def derive(P, V, width):
    """V is not a proven channel: find the code that stores V, run its block with a grid on a proven
    channel it loads, and fit V = k * channel + v0 (the ECU's own conversion)."""
    flash = P.flash; r13 = P.B.r13
    if not hasattr(P, '_W'): P._W = sites.words(flash)
    W = P._W
    off = (V - r13) & 0xFFFF
    if (V - r13) & 0xFFFFFFFF not in (off, (off - 0x10000) & 0xFFFFFFFF): return None
    op_st = {8: 38, 16: 44}[width]
    for i, w in enumerate(W):
        if w >> 26 != op_st or (w >> 16) & 31 != 13 or (w & 0xFFFF) != off: continue
        pcs = i * 4; rs = (w >> 21) & 31
        # proven channel loads (r13-relative) up to 200 instructions before the store, nearest first
        cands = []
        for k in range(1, 201):
            a = pcs - 4 * k; v = W[a // 4]; op = v >> 26
            if v == 0x4E800020 or (v & 0xFFFF0000) == 0x94210000: break
            if op in (34, 40, 42, 32) and (v >> 16) & 31 == 13:
                ea = (r13 + sites.sx(v & 0xFFFF)) & 0xFFFFFFFF
                if ea in P.chan: cands.append((a, ea, None))
            if op in (38, 44, 36) and (v >> 16) & 31 == 13 and k <= 60:      # the same value also stored to a proven channel
                ea = (r13 + sites.sx(v & 0xFFFF)) & 0xFFFFFFFF
                if ea in P.chan:
                    sreg_ = (v >> 21) & 31; st = a
                    for j in range(1, 6):          # start a few instructions earlier (compares on the value)
                        b_ = a - 4 * j
                        ii = list(sites.MD.disasm(flash[b_:b_ + 4], b_))
                        if not ii: break
                        mn = ii[0].mnemonic; o1 = ii[0].op_str.split(',')[0].strip()
                        if mn.startswith('b'): break
                        if o1 == 'r%d' % sreg_ and not mn.startswith('st') and not mn.startswith('cmp'): break
                        st = b_
                    cands.append((st, ea, sreg_))
        for lpc, ea, sreg in cands[:4]:
            ch = P.chan[ea]
            full = (1 << ch['bits']) - 1
            pts = []
            for f in (0.005, 0.01, 0.02, 0.04, 0.06, 0.1, 0.15, 0.2, 0.3, 0.4):
                x = int(f * full)
                try:
                    if sreg is None: r = P.B.call(lpc, ram=[(ea, ch['bits'] // 8, x)], stops=[pcs], maxn=20000)
                    else: r = P.B.call(lpc, regs={sreg: x}, stops=[pcs], maxn=20000)
                except RuntimeError:
                    break
                if r['pc'] != pcs: break
                pts.append((x, r['r'][rs] & ((1 << width) - 1)))
            vmax = (1 << width) - 1
            use = [(x, y) for x, y in pts if 0 < y < vmax]
            if len(use) < 4: continue
            (x0, y0), (x1, y1) = use[0], use[-1]
            if y1 == y0: continue
            k_ = (y1 - y0) / (x1 - x0); v0 = y0 - k_ * x0
            # refine: one more point near 90 % of V's range
            xr = int((0.9 * vmax - v0) / k_) if k_ > 0 else None
            if xr is not None and x1 < xr <= full:
                try:
                    r = P.B.call(lpc, ram=[(ea, ch['bits'] // 8, xr)], stops=[pcs], maxn=20000) if sreg is None else P.B.call(lpc, regs={sreg: xr}, stops=[pcs], maxn=20000)
                    if r['pc'] == pcs:
                        yr = r['r'][rs] & vmax
                        if 0 < yr < vmax: use.append((xr, yr)); x1, y1 = xr, yr
                except RuntimeError:
                    pass
            k_ = (y1 - y0) / (x1 - x0); v0 = y0 - k_ * x0
            if all(abs(y - (k_ * x + v0)) <= 1.01 for x, y in use):
                fac = ch['fac'] / k_; offp = ch['off'] - v0 * fac
                # snap the offset to the channel's own when within one LSB of V
                if abs(offp - ch['off']) <= abs(fac): offp = ch['off']
                return dict(fac=fac, off=offp, src=ch['name'], src_addr=ea, store=pcs, k=k_, v0=v0, n=len(use),
                            pts=use, tol=1.0 / max(1, abs(y1 - y0) - 1), load=lpc, how='load' if sreg is None else 'store of r%d' % sreg)
    return None


def prove_object(P, xdf, name, info, wrong):
    flash = P.flash
    explore.R2, explore.R13 = P.B.r2, P.B.r13
    ev = {k: [] for k in info}           # part -> list of evidence dicts
    for c, dd, R, loads, hit in explore.find_sites(flash, info):
        s, preset = exec_start(flash, dd['start'], c, P.B.r2, P.B.r13)
        d = routine.describe(flash, dd['target'])
        P.preset = preset
        try:
            seg = P.segments(s, c, d, info)
        except RuntimeError as e:
            print('   site %X: %s' % (c, e)); continue
        for part, tags in seg.items():
            for tag in sorted(tags):
                e = dict(site=c, start=s, routine=dd['target'], tag=tag)
                if tag.startswith('ax'):
                    k = int(tag[2:]); t = d['axtype'][k]; e['type'] = t
                    e['inreg'] = d['inputs'][k]
                    try:
                        e['tgrid'] = P.type_grid(s, c, d, k, info, part)
                    except RuntimeError as x:
                        e['tgrid'] = str(x)
                    inp = trace_input(flash, s, c, d['inputs'][k], P.B.r2, P.B.r13)
                    e['input'] = inp
                    if inp[0] == 'ram' and t:
                        try:
                            e['ugrid'] = P.unit_grid(s, c, d, k, info, part, t, inp)
                        except RuntimeError as x:
                            e['ugrid'] = str(x)
                        e['chan'] = P.chan.get(inp[1])
                else:
                    e['type'] = d['dtype']
                    try:
                        e['consumer'] = P.consumer(s, c)
                    except RuntimeError as x:
                        e['consumer'] = str(x)
                ev[part].append(e)
    for c in {e['site'] for es in ev.values() for e in es}:
        al = any(isinstance(e.get('tgrid'), dict) and sum(1 for v in e['tgrid'].values() if v[0] == v[1]) == 1
                 for es in ev.values() for e in es if e['site'] == c and e['tag'].startswith('ax'))
        for es in ev.values():
            for e in es:
                if e['site'] == c: e['site_aligned'] = al
    return ev


def verdict(P, xdf, name, part, p, evs, wrong_part):
    cur, lin = cur_desc(p)
    if not evs:
        return cur, '', 'no_evidence', 'no library lookup call found reading this part (static call scan + bench read map)'
    notes = []; fix = []; proven = {}
    use = []
    for e in evs:
        if e['tag'].startswith('ax'):
            tg = e.get('tgrid')
            if not (isinstance(tg, dict) and sum(1 for v in tg.values() if v[0] == v[1]) == 1):
                notes.append('call %X->%X %s: the XDF part does not line up with the axis the routine searches (synthetic test exact for neither type: %s); not used' % (e['site'], e['routine'], e['tag'], tg))
                continue
        elif not e.get('site_aligned'):
            notes.append('call %X->%X values: no axis of this call lines up with this object; not used' % (e['site'], e['routine']))
            continue
        use.append(e)
    if not use:
        return cur, '', 'no_evidence', ' | '.join(notes)
    for e in use:
        site = '%X->%X' % (e['site'], e['routine'])
        t = e.get('type')
        if e['tag'].startswith('ax'):
            tg = e.get('tgrid'); tgs = ''
            if isinstance(tg, dict):
                tgs = ' synthetic axis: ' + ', '.join('%s %d/%d exact' % (k, v[0], v[1]) for k, v in tg.items())
                okt = [k for k, v in tg.items() if v[0] == v[1]]
                if len(okt) == 1 and okt[0] != t: tgs += ' (!! differs from code reading %s)' % t
                if len(okt) == 1: t = okt[0]
            proven['type'] = t
            s_ = 'call %s %s (axis %s, input %s): breakpoints read as %s;%s' % (site, e['tag'], e['tag'][2:], e['inreg'], t, tgs)
            inp = e.get('input')
            if inp and inp[0] == 'ram':
                ch = e.get('chan')
                ug = e.get('ugrid')
                s_ += '; input = RAM 0x%X (%d bit%s, loaded at %X)' % (inp[1], inp[2], ', ' + inp[3] if inp[3] else '', inp[4])
                if isinstance(ug, tuple):
                    s_ += '; unit grid: variable written with each raw breakpoint / midpoint -> %d/%d positions exact' % (ug[0], ug[1])
                    if ug[2]: s_ += ' (first misses x,got,exp: %s)' % ', '.join('%d,%s,%X' % (a, ('%X' % b) if b is not None else '-', c) for a, b, c in ug[2][:3])
                    if ch and ug[0] == ug[1]:
                        proven['lin'] = (ch['fac'], ch['off']); proven['chan'] = ch
                        s_ += '; 0x%X = %s, proven %s %s' % (inp[1], ch['name'], 'word' if ch['bits'] == 16 else 'byte', eqs(ch['fac'], ch['off']))
                    elif ug[0] == ug[1]:
                        dv = derive(P, inp[1], inp[2])
                        if dv:
                            proven['lin'] = (dv['fac'], dv['off']); proven['tol'] = dv['tol']
                            s_ += ('; 0x%X is not in the channel list, but the ECU code storing it at %X computes it from %s (0x%X): '
                                   'run from the %s at %X with %d values of %s gives 0x%X = %.6g x %s %+.3g (floor), i.e. 0x%X = %s (+-%.1f%%)' % (inp[1], dv['store'], dv['src'], dv['src_addr'], dv['how'], dv['load'], dv['n'], dv['src'],
                                   inp[1], dv['k'], dv['src'], dv['v0'], inp[1], eqs(dv['fac'], dv['off']), 100 * dv['tol']))
                        else:
                            s_ += '; 0x%X is not a proven channel and no proven source found for it (factor not settled)' % inp[1]
            elif inp:
                s_ += '; input from register r%d (%s), not a RAM variable' % (inp[1], inp[2])
            notes.append(s_)
        else:
            proven['dtype'] = t
            s_ = 'call %s values read as %s' % (site, t)
            cons = e.get('consumer')
            if cons and cons[0] == 'float':
                _, pc, m, other, cval, fac, chain = cons
                s_ += '; result converted to float (%s) and %s by %s = %.9g at %X (value read on the bench at that instruction) -> physical = raw x %.9g' % (chain, 'divided' if m.startswith('fdiv') else 'multiplied', other, cval, pc, fac)
                proven['zlin'] = (fac, 0.0)
            elif cons and cons[0] == 'store':
                ch = P.chan.get(cons[1])
                s_ += '; result stored to RAM 0x%X (%d bit)%s' % (cons[1], cons[2], (' = %s proven %s' % (ch['name'], eqs(ch['fac'], ch['off']))) if ch else ' (not a proven channel)')
                if ch and ch['bits'] == p['bits']: proven['zlin'] = (ch['fac'], ch['off'])
            notes.append(s_)
    # structure: an XDF 'z' that the routine searches as an axis, or an XDF axis read as values
    tags = {e['tag'] for e in use}
    if (part == 'z' and any(t_.startswith('ax') for t_ in tags)) or (part != 'z' and tags == {'z'}):
        what = ('breakpoints of axis %s (searched against the input, not interpolated values)' % ','.join(sorted(t_[2:] for t_ in tags if t_.startswith('ax')))) if part == 'z' else 'interpolated values, not breakpoints'
        fix.append('structure: the routine reads this part as ' + what)
    # compare with the XDF
    t = proven.get('type') or proven.get('dtype')
    peq = []
    disputed = (wrong_part or '').lower()
    settled = False
    if t:
        bits, sg = TYPES[t]
        peq.append(t)
        if bits != p['bits']: fix.append('size %d bit -> %d bit' % (p['bits'], bits))
        if sg != p['signed']: fix.append('%s -> %s' % ('signed' if p['signed'] else 'unsigned', 'signed' if sg else 'unsigned'))
        if ('signed' in disputed or 'bit' in disputed) and not re.search(r"'x[^']*' = x \*", disputed): settled = True
    lin2 = proven.get('lin') or proven.get('zlin')
    if lin2:
        peq.append(eqs(*lin2))
        tol = max(2e-3, proven.get('tol', 0))
        if lin is not None and proven.get('tol') and abs(lin[0] - lin2[0]) <= tol * abs(lin2[0]):
            lin2 = (lin[0], lin2[1] if abs(lin2[1] - lin[1]) > tol * max(1, abs(lin[1])) + abs(lin[0]) else lin[1])   # XDF value inside the measured interval
            peq[-1] = eqs(*lin2)
        if lin is None or abs(lin[0] - lin2[0]) > tol * abs(lin2[0]) or abs(lin[1] - lin2[1]) > 1e-6 + tol * max(1, abs(lin2[1])) + abs(lin2[0]):
            fix.append('conversion %s -> %s' % (p['eq'], eqs(*lin2)))
        settled = True
    if not disputed: settled = settled or bool(lin2)
    if fix: v = 'fix'
    elif settled: v = 'proven_current'
    else: v = 'no_evidence'
    if v == 'fix' and any(f.endswith('signed') for f in fix) and not any('bit' in f for f in fix):
        # sign only: say whether the stored breakpoints change
        vals = raw_axis(P.flash, p['addr'], p['n'], 'u8' if p['bits'] == 8 else 'u16') if p['bits'] in (8, 16) else []
        top = sum(1 for x in vals if x >= (1 << (p['bits'] - 1)))
        notes.append('%d of %d stored values have the top bit set%s' % (top, len(vals), ' (physical values change)' if top else ' (physical values unchanged; type only)'))
    return cur, ', '.join(peq) + ((' [' + '; '.join(fix) + ']') if fix else ''), v, ' | '.join(notes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('prog'); ap.add_argument('xdf'); ap.add_argument('names', nargs='?')
    ap.add_argument('--control', action='store_true', help='use the applied fixes list instead of unproven')
    ap.add_argument('--fixes', action='store_true', help='control: the axis fixes already applied (xdf_fixes_applied)')
    ap.add_argument('--csv')
    a = ap.parse_args()
    rows = list(csv.DictReader(open(r'D:\Foundation\emulators\me9\out\xdf_conversions_2026-12-17.csv')))
    wrong = {}
    for r in rows:
        if r['xdf'] != a.xdf: continue
        if a.control:
            if r['verdict'] == 'wrong (data)' and r['type'] in ('MAP', 'CURVE'): wrong[r['name']] = r['wrong']
        elif r['verdict'] == 'unproven' and r['type'] != 'VALUE': wrong[r['name']] = r['wrong']
    if a.fixes:
        wrong = {}
        for r in csv.DictReader(open(r'D:\Foundation\emulators\me9\out\xdf_fixes_applied_2026-12-17.csv')):
            if r['xdf'] != a.xdf or r['applied'] != '1' or r['kind'] not in ('conversion x', 'conversion y'): continue
            old, new = r['change'].split(' -> ')
            seg = "%s axis (applied fix): '%s' = x * (was), now '%s'" % (r['kind'][-1], old, new)
            wrong[r['name']] = (wrong[r['name']] + '; ' + seg) if r['name'] in wrong else seg
    if a.names: wrong = {n: wrong.get(n, '') for n in a.names.split(',')}
    P = Prover2(a.prog)
    out = []
    seen = set()
    for name, title, kind, info in xdfcheck.xdf_objects(os.path.join(xdfcheck.XDFDIR, a.xdf)):
        if name not in wrong or name in seen: continue
        seen.add(name)
        ev = prove_object(P, a.xdf, name, info, wrong[name])
        wp = split_wrong(wrong[name])
        parts = [k for k in sorted(info) if k in wp] or sorted(info)
        for k in sorted(info):
            tg = {e['tag'] for e in ev[k]}
            if k not in parts and ((k == 'z' and any(t.startswith('ax') for t in tg)) or (k != 'z' and tg == {'z'})): parts.append(k)
        for part in parts:
            cur, peq, v, evid = verdict(P, a.xdf, name, part, info[part], ev[part], wp.get(part))
            row = dict(xdf=a.xdf, name=name, part=part, current_eq=cur, proven_eq=peq, verdict=v,
                       evidence='%s: %s' % (a.prog, evid), disputed=wp.get(part, ''))
            out.append(row)
            print('%-12s %s %-8s %-40s %-40s %s' % (name, part, v, cur[:40], peq[:40], evid[:300]))
    if a.csv and out:
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), lineterminator='\n'); w.writeheader(); w.writerows(out)


if __name__ == '__main__':
    main()
