"""List the functions in a code range: start, end, loads used (lbz/extsb, lhz, lha), compare kinds, calls."""
import sys, capstone, re
f = open(sys.argv[1], 'rb').read(); a0, a1 = int(sys.argv[2], 16), int(sys.argv[3], 16)
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
ins = list(md.disasm(f[a0:a1], a0))
start = a0; feat = {}
def flush(end):
    print('%06X-%06X %s' % (start, end, ' '.join('%s:%d' % kv for kv in sorted(feat.items()))))
for i in ins:
    m = i.mnemonic
    if m in ('lbz', 'lbzx', 'lbzu', 'lhz', 'lhzx', 'lhzu', 'lha', 'lhax', 'lhau', 'extsb', 'extsh', 'cmpw', 'cmplw', 'divwu', 'divw', 'mullw', 'bl', 'lwz', 'lwzx', 'mulhwu'):
        k = m.rstrip('xu') if m not in ('divwu', 'mulhwu') else m
        if m == 'bl': k = 'bl' + i.op_str
        feat[k] = feat.get(k, 0) + 1
    if m == 'blr':
        flush(i.address); start = i.address + 4; feat = {}
