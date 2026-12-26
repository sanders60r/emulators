"""Constant-address loads/stores: io.py code.pkl hits.pkl -> {ea: [(pc, mnemonic, stored value or None)]}.
Tracks lis/li/addi/ori/mr in straight-line code; r13 = 0x7FFFF0, r2 = 0x18030 (boot) / 0x5CB1F0 (application)."""
import pickle, sys, collections, re
code = pickle.load(open(sys.argv[1], 'rb'))
LS = re.compile(r'^(l|st)(b|h|w|ha|fs|fd|mw)(u?)$')
regs = {}; prev = None
hits = collections.defaultdict(list)      # ea -> [(pc, mnem, val?)]
eas = collections.Counter()
for a in sorted(code):
    m, o = code[a]
    if prev is None or a != prev + 4: regs = {}
    prev = a
    ops = [x.strip() for x in o.split(',')]
    try:
        if m == 'lis': regs[ops[0]] = (int(ops[1], 0) << 16) & 0xFFFFFFFF; continue
        if m == 'li': regs[ops[0]] = int(ops[1], 0) & 0xFFFFFFFF; continue
        if m in ('addi', 'addis') and ops[1] in regs:
            v = int(ops[2], 0) << (16 if m == 'addis' else 0); regs[ops[0]] = (regs[ops[1]] + v) & 0xFFFFFFFF; continue
        if m in ('ori', 'oris') and ops[1] in regs:
            regs[ops[0]] = regs[ops[1]] | (int(ops[2], 0) << (16 if m == 'oris' else 0)); continue
        if m == 'mr' and ops[1] in regs: regs[ops[0]] = regs[ops[1]]; continue
    except ValueError: pass
    mm = LS.match(m)
    if mm and len(ops) == 2 and '(' in ops[1]:
        d, b = ops[1].rstrip(')').split('(')
        base = {'r13': 0x7FFFF0, 'r2': 0x18030 if a < 0x80000 else 0x5CB1F0}.get(b, regs.get(b))
        if base is not None:
            ea = (base + int(d, 0)) & 0xFFFFFFFF
            val = regs.get(ops[0]) if m.startswith('st') else None
            hits[ea].append((a, m, val))
    if ops and ops[0] in regs and not m.startswith(('st', 'cmp', 'b', 'mt')): regs.pop(ops[0], None)
pickle.dump(dict(hits), open(sys.argv[2], 'wb'))
