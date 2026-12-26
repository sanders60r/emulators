"""A small two-pass SH-2A assembler, just enough to build the clean-room Denso restyling SBL.
Big-endian. Output is cross-checked against capstone (CS_ARCH_SH / CS_MODE_SH2A) in the self-test.

Supported (the forms the SBL needs):
  nop  rts  rts/n
  mov   #imm8,Rn | Rm,Rn
  movi20 #imm20,Rn
  lea   Rn,=imm32            (pseudo: mov.l @(disp,PC),Rn + literal pool)
  mov.l Rm,@Rn | @Rm,Rn | Rm,@-Rn | @Rm+,Rn | @(d,Rm),Rn | Rm,@(d,Rn)
  mov.w Rm,@Rn | @Rm,Rn
  mov.b Rm,@Rn | @Rm,Rn
  add/sub/and/or/xor  Rm,Rn ;  add #imm8,Rn
  cmp/eq #imm8,R0 ;  cmp/eq|cmp/hs|cmp/ge|cmp/hi|cmp/gt Rm,Rn ;  tst Rm,Rn | #imm8,R0
  extu.b|extu.w Rm,Rn ;  shll|shlr|shll2|shll8|shll16|shlr8|shlr16 Rn ;  shld Rm,Rn
  dt Rn ;  movt Rn
  bt|bf|bt/s|bf/s|bra|bsr  label
  jmp @Rn ;  jsr @Rn
  sts.l pr,@-Rn ;  lds.l @Rn+,pr
  .long value|label ;  .align n ;  .ltorg ;  label:
"""
import re, struct


class AsmError(Exception):
    pass


def _reg(t):
    t = t.strip().lower()
    if not re.fullmatch(r'r\d+', t):
        raise AsmError('expected register, got %r' % t)
    n = int(t[1:])
    if not 0 <= n <= 15:
        raise AsmError('bad register %r' % t)
    return n


def _imm(t, labels=None):
    t = t.strip()
    if t.startswith('#'):
        t = t[1:]
    if labels and t in labels:
        return labels[t]
    return int(t, 0)


class Asm:
    def __init__(self, org=0):
        self.org = org
        self.lines = []          # (kind, addr, data) collected in pass1 as (kind, operands, src)
        self.labels = {}
        self.items = []          # pass1 list of dicts: {addr,size,enc(fn)|raw}
        self.pool = []           # pending (value, is_label, slot_addr) for current ltorg

    # ---- public ----
    def feed(self, text):
        for raw in text.splitlines():
            s = raw.split(';', 1)[0].rstrip()
            if not s.strip():
                continue
            self.lines.append(s)
        return self

    def assemble(self):
        # Pass 1: assign addresses and sizes; record label definitions.
        addr = self.org
        prog = []
        pending_pool = []
        for s in self.lines:
            s = s.strip()
            m = re.match(r'^(\w+):\s*(.*)$', s)
            while m and (m.group(1) not in _MNEMS):   # one or more labels on a line
                self.labels[m.group(1)] = addr
                s = m.group(2)
                m = re.match(r'^(\w+):\s*(.*)$', s)
            s = s.strip()
            if not s:
                continue
            op, _, rest = s.partition(' ')
            op = op.lower()
            args = [a.strip() for a in rest.split(',')] if rest.strip() else []
            if op == '.align':
                n = int(args[0], 0)
                while addr % n:
                    prog.append(('raw', addr, b'\x00')); addr += 1
                continue
            if op == '.long':
                prog.append(('long', addr, args[0])); addr += 4; continue
            if op == '.ltorg':
                addr = self._flush_pool_pass1(prog, addr, pending_pool); continue
            if op == 'lea':
                # reserve a pool slot; mov.l @(d,pc),Rn is 2 bytes
                rn = args[0]; val = args[1].lstrip('=')
                pending_pool.append(val)
                prog.append(('lea', addr, (rn, val))); addr += 2; continue
            if op == 'movi20':
                prog.append(('movi20', addr, args)); addr += 4; continue
            if op == 'ldc':
                # load a 32-bit constant with the smallest pool-free encoding
                rn = args[0]
                v = int(args[1].lstrip('='), 0) & 0xFFFFFFFF
                sv = v - 0x100000000 if v >= 0x80000000 else v

                def _fits20(x):
                    xs = x - 0x100000000 if x >= 0x80000000 else x
                    return -0x80000 <= xs <= 0x7FFFF
                if -128 <= sv <= 127:
                    prog.append(('ins', addr, ('mov', ['#%d' % sv, rn]))); addr += 2
                elif _fits20(v):
                    prog.append(('movi20', addr, ['#0x%X' % v, rn])); addr += 4
                elif (v & 0xFFFF) == 0 and _fits20(v >> 16):
                    prog.append(('movi20', addr, ['#0x%X' % (v >> 16), rn])); addr += 4
                    prog.append(('ins', addr, ('shll16', [rn]))); addr += 2
                elif (v & 0xFF) == 0 and _fits20(v >> 8):
                    prog.append(('movi20', addr, ['#0x%X' % (v >> 8), rn])); addr += 4
                    prog.append(('ins', addr, ('shll8', [rn]))); addr += 2
                else:
                    raise AsmError('ldc cannot build 0x%X without a literal pool' % v)
                continue
            if op not in _MNEMS:
                raise AsmError('unknown op %r' % op)
            prog.append(('ins', addr, (op, args))); addr += 2
        addr = self._flush_pool_pass1(prog, addr, pending_pool)
        self._prog = prog
        self._end = addr
        return self._emit()

    # ---- internals ----
    def _flush_pool_pass1(self, prog, addr, pending):
        if not pending:
            return addr
        if addr % 4:
            prog.append(('raw', addr, b'\x00' * (4 - addr % 4))); addr += 4 - addr % 4
        seen = []
        for val in pending:              # dedup: one slot per distinct constant, shared by all leas
            if val not in seen:
                seen.append(val)
        for val in seen:
            prog.append(('poollong', addr, val)); addr += 4
        pending.clear()
        return addr

    def _emit(self):
        out = bytearray()
        base = self.org
        # map addr -> pool slot address for each lea (nearest matching slot ahead; slots are shared)
        pool_slots = [(a, v) for (k, a, v) in self._prog if k == 'poollong']
        for kind, addr, data in self._prog:
            assert base + len(out) == addr, (hex(base + len(out)), hex(addr), kind)
            if kind == 'raw':
                out += data
            elif kind in ('long', 'poollong'):
                v = self._val(data if kind == 'poollong' else data)
                out += struct.pack('>I', v & 0xFFFFFFFF)
            elif kind == 'movi20':
                out += struct.pack('>I', _enc_movi20(data, self.labels))
            elif kind == 'lea':
                rn, val = data
                slot = None
                for (sa, sv) in pool_slots:
                    if sv == val and sa > addr and (slot is None or sa < slot):
                        slot = sa
                if slot is None:
                    raise AsmError('no pool slot for lea =%s at %X' % (val, addr))
                disp = (slot - ((addr & ~3) + 4)) >> 2
                if not 0 <= disp <= 255:
                    raise AsmError('lea pool out of range at %X (disp=%d)' % (addr, disp))
                out += struct.pack('>H', 0xD000 | (_reg(rn) << 8) | disp)
            elif kind == 'ins':
                op, args = data
                out += struct.pack('>H', _MNEMS[op](op, args, addr, self.labels))
        return bytes(out)

    def _val(self, t):
        t = t.strip()
        if t in self.labels:
            return self.labels[t]
        return int(t, 0)


# ---------- encoders ----------
def _enc_movi20(args, labels):
    rn = _reg(args[1]); imm = _imm(args[0], labels) & 0xFFFFF
    w0 = (rn << 8) | (((imm >> 16) & 0xF) << 4)
    return (w0 << 16) | (imm & 0xFFFF)


def _rr(base):
    def f(op, a, addr, labels):
        return base | (_reg(a[1]) << 8) | (_reg(a[0]) << 4)
    return f


def _movl(op, a, addr, labels):
    s, t = a[0], a[1]
    if re.fullmatch(r'r\d+', s) and t.startswith('@-'):          # mov.l Rm,@-Rn
        return 0x2006 | (_reg(t[2:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'@r\d+\+', s) and re.fullmatch(r'r\d+', t):  # mov.l @Rm+,Rn
        return 0x6006 | (_reg(t) << 8) | (_reg(s[1:-1]) << 4)
    if re.fullmatch(r'r\d+', s) and re.fullmatch(r'@r\d+', t):    # mov.l Rm,@Rn
        return 0x2002 | (_reg(t[1:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'@r\d+', s) and re.fullmatch(r'r\d+', t):    # mov.l @Rm,Rn
        return 0x6002 | (_reg(t) << 8) | (_reg(s[1:]) << 4)
    m = re.fullmatch(r'@\((\w+),(r\d+)\)', s)
    if m and re.fullmatch(r'r\d+', t):                           # mov.l @(d,Rm),Rn
        return 0x5000 | (_reg(t) << 8) | (_reg(m.group(2)) << 4) | ((_imm(m.group(1)) >> 2) & 0xF)
    m = re.fullmatch(r'@\((\w+),(r\d+)\)', t)
    if m and re.fullmatch(r'r\d+', s):                           # mov.l Rm,@(d,Rn)
        return 0x1000 | (_reg(m.group(2)) << 8) | (_reg(s) << 4) | ((_imm(m.group(1)) >> 2) & 0xF)
    raise AsmError('bad mov.l %r,%r' % (s, t))


def _movw(op, a, addr, labels):
    s, t = a[0], a[1]
    if re.fullmatch(r'r\d+', s) and re.fullmatch(r'@r\d+', t):
        return 0x2001 | (_reg(t[1:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'r\d+', s) and re.fullmatch(r'@-r\d+', t):     # mov.w Rm,@-Rn
        return 0x2005 | (_reg(t[2:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'@r\d+', s) and re.fullmatch(r'r\d+', t):
        return 0x6001 | (_reg(t) << 8) | (_reg(s[1:]) << 4)
    if re.fullmatch(r'@r\d+\+', s) and re.fullmatch(r'r\d+', t):    # mov.w @Rm+,Rn
        return 0x6005 | (_reg(t) << 8) | (_reg(s[1:-1]) << 4)
    raise AsmError('bad mov.w %r,%r' % (s, t))


def _movb(op, a, addr, labels):
    s, t = a[0], a[1]
    if re.fullmatch(r'r\d+', s) and re.fullmatch(r'@r\d+', t):
        return 0x2000 | (_reg(t[1:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'r\d+', s) and re.fullmatch(r'@-r\d+', t):     # mov.b Rm,@-Rn
        return 0x2004 | (_reg(t[2:]) << 8) | (_reg(s) << 4)
    if re.fullmatch(r'@r\d+', s) and re.fullmatch(r'r\d+', t):
        return 0x6000 | (_reg(t) << 8) | (_reg(s[1:]) << 4)
    if re.fullmatch(r'@r\d+\+', s) and re.fullmatch(r'r\d+', t):    # mov.b @Rm+,Rn
        return 0x6004 | (_reg(t) << 8) | (_reg(s[1:-1]) << 4)
    raise AsmError('bad mov.b %r,%r' % (s, t))


def _mov(op, a, addr, labels):
    s, t = a[0], a[1]
    if s.startswith('#'):
        return 0xE000 | (_reg(t) << 8) | (_imm(s, labels) & 0xFF)
    return 0x6003 | (_reg(t) << 8) | (_reg(s) << 4)      # mov Rm,Rn


def _addimm_or_rr(op, a, addr, labels):
    if a[0].startswith('#'):
        return 0x7000 | (_reg(a[1]) << 8) | (_imm(a[0], labels) & 0xFF)
    return 0x300C | (_reg(a[1]) << 8) | (_reg(a[0]) << 4)


def _cmpeq(op, a, addr, labels):
    if a[0].startswith('#'):
        return 0x8800 | (_imm(a[0], labels) & 0xFF)       # cmp/eq #imm,R0
    return 0x3000 | (_reg(a[1]) << 8) | (_reg(a[0]) << 4)


def _tst(op, a, addr, labels):
    if a[0].startswith('#'):
        return 0xC800 | (_imm(a[0], labels) & 0xFF)
    return 0x2008 | (_reg(a[1]) << 8) | (_reg(a[0]) << 4)


def _branch(base):
    def f(op, a, addr, labels):
        tgt = labels[a[0]] if a[0] in labels else int(a[0], 0)
        disp = (tgt - (addr + 4)) >> 1
        wide = base in (0xA000, 0xB000)
        lo, hi = (-2048, 2047) if wide else (-128, 127)
        if not lo <= disp <= hi:
            raise AsmError('branch out of range to %s (disp=%d) at %X' % (a[0], disp, addr))
        return base | (disp & (0xFFF if wide else 0xFF))
    return f


def _unary(base):
    return lambda op, a, addr, labels: base | (_reg(a[0]) << 8)


def _jmp(base):
    return lambda op, a, addr, labels: base | (_reg(a[0][1:]) << 8)   # @Rn


_MNEMS = {
    'nop': lambda *x: 0x0009,
    'rts': lambda *x: 0x000B,
    'rts/n': lambda *x: 0x006B,
    'sett': lambda *x: 0x0018,
    'clrt': lambda *x: 0x0008,
    'mov': _mov,
    'mov.l': _movl, 'mov.w': _movw, 'mov.b': _movb,
    'add': _addimm_or_rr,
    'sub': _rr(0x3008), 'and': _rr(0x2009), 'or': _rr(0x200B), 'xor': _rr(0x200A),
    'cmp/eq': _cmpeq, 'cmp/hs': _rr(0x3002), 'cmp/ge': _rr(0x3003),
    'cmp/hi': _rr(0x3006), 'cmp/gt': _rr(0x3007),
    'tst': _tst,
    'extu.b': _rr(0x600C), 'extu.w': _rr(0x600D),
    'shld': _rr(0x400D),
    'shll': _unary(0x4000), 'shlr': _unary(0x4001),
    'shll2': _unary(0x4008), 'shlr2': _unary(0x4009),
    'shll8': _unary(0x4018), 'shlr8': _unary(0x4019),
    'shll16': _unary(0x4028), 'shlr16': _unary(0x4029),
    'dt': _unary(0x4010), 'movt': _unary(0x0029),
    'cmp/pl': _unary(0x4015), 'cmp/pz': _unary(0x4011),
    'bt': _branch(0x8900), 'bf': _branch(0x8B00),
    'bt/s': _branch(0x8D00), 'bf/s': _branch(0x8F00),
    'bra': _branch(0xA000), 'bsr': _branch(0xB000),
    'jmp': _jmp(0x402B), 'jsr': _jmp(0x400B),
    'sts.l': lambda op, a, addr, labels: 0x4022 | (_reg(a[1][2:]) << 8),  # sts.l pr,@-Rn
    'lds.l': lambda op, a, addr, labels: 0x4026 | (_reg(a[0][1:-1]) << 8),  # lds.l @Rn+,pr
}


def asm(text, org=0):
    return Asm(org).feed(text).assemble()


# ------------------------------------------------------------------ self-test
def _selftest():
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_SH, capstone.CS_MODE_SH2A | capstone.CS_MODE_BIG_ENDIAN)
    md.detail = False
    src = """
    start:
        sts.l  pr,@-r15
        mov    #32,r0
        movi20 #0xAA01,r1
        lea    r2,=0xFFFFA902
        mov.w  r1,@r2
        lea    r3,=0x80800000
        mov    #0x20,r0
        mov.b  r0,@r3
        mov    #-48,r0
        mov.b  r0,@r3
        add    #1,r4
        cmp/eq r4,r5
        bt     done
        dt     r6
        bf     start
    done:
        lds.l  @r15+,pr
        rts/n
    """
    code = asm(src, 0xFFF88800)
    # round-trip through capstone and print
    print("assembled %d bytes @ 0xFFF88800" % len(code))
    ok = True
    for ins in md.disasm(code, 0xFFF88800):
        print("  %08X: %-12s %s %s" % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str))
    # a couple of exact-encoding assertions vs the 13A200 listing
    checks = [
        ("movi20 #0xFFF88800,r2", asm("movi20 #0xFFF88800,r2")[:4].hex(), "02808800"),
        ("jmp @r4",               asm("jmp @r4")[:2].hex(),               "442b"),
        ("mov.l r6,@r2",          asm("mov.l r6,@r2")[:2].hex(),          "2262"),
        ("mov.l @r2,r0",          asm("mov.l @r2,r0")[:2].hex(),          "6022"),
        ("sts.l pr,@-r15",        asm("sts.l pr,@-r15")[:2].hex(),        "4f22"),
        ("mov #39,r0",            asm("mov #39,r0")[:2].hex(),            "e027"),
        ("cmp/eq r5,r0",          asm("cmp/eq r5,r0")[:2].hex(),          "3050"),
    ]
    for name, got, want in checks:
        flag = "OK" if got == want else "FAIL"
        if got != want:
            ok = False
        print("  check %-22s got %-8s want %-8s  %s" % (name, got, want, flag))
    print("SELFTEST", "PASS" if ok else "FAIL")
    return ok


if __name__ == '__main__':
    import sys
    sys.exit(0 if _selftest() else 1)
