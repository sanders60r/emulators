"""Backward slice over an execution log (register log + access trace) of the C core."""
import re, struct, capstone as C
md = C.Cs(C.CS_ARCH_SH, C.CS_MODE_BIG_ENDIAN | C.CS_MODE_SH2 | C.CS_MODE_SHFPU)
_dis = {}
def dis(op, pc):
    k = (op, pc)
    if k not in _dis:
        r = list(md.disasm(struct.pack('>H', op), pc))
        _dis[k] = (r[0].mnemonic, r[0].op_str) if r else ('?', '')
    return _dis[k]
STK = (0xFFFF0B00, 0xFFFF1700)
def is_var(a): return 0xFFFF0000 <= a < 0xFFFFC000 and not STK[0] <= a < STK[1]
REG = re.compile(r'^(r\d+|fr\d+|fpul|macl|mach|gbr|pr|sr)$')
def ops(s): return [x.strip() for x in s.split(',')] if s else []
class Log:
    def __init__(self, rl, tr):
        self.rl = rl; self.tr = tr
    def acc(self, i):
        """accesses made by record i"""
        a = self.rl[i][6]; pc = self.rl[i][0]
        b = self.rl[i + 1][6] if i + 1 < len(self.rl) else a + 8
        return [t for t in self.tr[a:b] if t[0] == pc]
    def regval(self, i, r):
        pc, op, R, fpul, F, sr, ti = self.rl[i]
        if r == 'fpul': return fpul
        if r.startswith('fr'): return F[int(r[2:])]
        if r.startswith('r'): return R[int(r[1:])]
        return None
    def defs(self, i):
        pc, op = self.rl[i][0], self.rl[i][1]
        m, o = dis(op, pc); ol = ops(o)
        if m.startswith(('cmp', 'tst', 'b', 'j', 'rts', 'nop', 'clr', 'set', 'ldc', 'fcmp', 'mov.') ) and m.startswith('mov.') and ol and ol[-1].startswith('@'): return []
        if m.startswith(('cmp', 'tst', 'bt', 'bf', 'bra', 'bsr', 'jmp', 'jsr', 'rts', 'nop', 'fcmp', 'clrt', 'sett')): return []
        if m in ('mul.l', 'mulu.w', 'muls.w', 'dmulu.l', 'dmuls.l', 'mac.w', 'mac.l'): return ['macl']
        if m in ('ftrc', 'flds', 'lds') and ol and ol[-1] == 'fpul': return ['fpul']
        if ol and REG.match(ol[-1]): return [ol[-1]]
        return []
    def srcs(self, i):
        """(kind, value) sources: ('reg', name) / ('mem', address, size, value) / ('const', v)"""
        pc, op = self.rl[i][0], self.rl[i][1]
        m, o = dis(op, pc); ol = ops(o); out = []
        rd = [t for t in self.acc(i) if not t[3]]
        for x in ol[:-1] if len(ol) > 1 else ol:
            if x.startswith('@') or x.startswith('0x'):
                if rd:
                    t = rd[0]
                    if t[1] < 0x100000: out.append(('const', t[4]))
                    else: out.append(('mem', t[1], t[2], t[4]))
            elif x.startswith('#'): out.append(('const', x))
            elif REG.match(x): out.append(('reg', x))
        if len(ol) == 2 and m not in ('mov', 'fmov', 'mov.b', 'mov.w', 'mov.l', 'fmov.s', 'extu.b', 'extu.w', 'exts.b', 'exts.w',
                                       'sts', 'lds', 'float', 'ftrc', 'flds', 'fsts', 'neg', 'not', 'fneg', 'fabs', 'swap.b', 'swap.w', 'mova'):
            if REG.match(ol[-1]): out.append(('reg', ol[-1]))      # two-operand ALU: dest is a source too
        if len(ol) == 1 and REG.match(ol[0]): out.append(('reg', ol[0]))   # shll2 rN etc.
        if m == 'sts' and ol and ol[0] == 'macl': out = [('reg', 'macl')]
        return out
    def last_def(self, i, r):
        for j in range(i - 1, max(-1, i - 4000), -1):
            if r in self.defs(j): return j
        return None
    def last_store(self, i, addr):
        ti = self.rl[i][6]
        for k in range(ti - 1, max(-1, ti - 200000), -1):
            t = self.tr[k]
            if t[3] and t[1] <= addr < t[1] + t[2]: return k
        return None
    def rec_of_trace(self, k, near):
        pc = self.tr[k][0]
        for j in range(near, max(-1, near - 20000), -1):
            if self.rl[j][0] == pc and self.rl[j][6] <= k: return j
        return None
    def slice(self, i, r, depth=0, path=(), seen=None):
        """leaves feeding register r before record i: [(('var', addr, size, value) | ('const', v), path)]"""
        seen = set() if seen is None else seen
        if depth > 25 or (i, r) in seen: return []
        seen.add((i, r))
        j = self.last_def(i, r)
        if j is None: return [(('unknown', r), path)]
        m, o = dis(self.rl[j][1], self.rl[j][0])
        p2 = path + ('%06X %s %s' % (self.rl[j][0], m, o),)
        out = []
        for s in self.srcs(j):
            if s[0] == 'const': out.append((s, p2))
            elif s[0] == 'reg':
                if s[1] == r and m in ('mov', 'fmov'): continue
                out += self.slice(j, s[1], depth + 1, p2, seen)
            elif s[0] == 'mem':
                a, n, v = s[1], s[2], s[3]
                if is_var(a): out.append((('var', a, n, v), p2))
                elif STK[0] <= a < STK[1]:
                    k = self.last_store(j, a)
                    if k is None: out.append((('stack?', a), p2)); continue
                    jj = self.rec_of_trace(k, j)
                    if jj is None: out.append((('store-unlogged', self.tr[k][0]), p2)); continue
                    mm, oo = dis(self.rl[jj][1], self.rl[jj][0]); src = ops(oo)[0]
                    if REG.match(src): out += self.slice(jj, src, depth + 1, p2 + ('%06X %s %s' % (self.rl[jj][0], mm, oo),), seen)
                else: out.append((('io', a), p2))
        return out
