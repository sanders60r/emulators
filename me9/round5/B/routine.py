"""Static description of one lookup library routine (read from its code, used to pick the registers
and the stop points; every claim is then checked by running it):
  inputs   [reg per axis]          - argument register compared with the breakpoints (axis order)
  axtype   ['u8'|'s8'|'u16'|'s16'] - how the breakpoints are loaded (lbz / lbz+extsb / lhz / lha)
  posstop  [pc, reg] per axis      - stop right after 'slwi r12,rI,16 / add rP,rF,r12' (rP = idx<<16|frac)
  dtype    'u8'|'s8'|'u16'|'s16'|None - how the values are loaded (inner interpolation or curve tail)
  inner    address of the value interpolation called, or None"""
import capstone, functools
import sites

MD = sites.MD


def _ops(i): return i.op_str.replace(' ', '').split(',')


def ltype(loads):
    m = set(loads)
    if 'lha' in m: return 's16'
    if 'lhz' in m: return 'u16'
    if 'lbz' in m and 'extsb' in m: return 's8'
    if 'lbz' in m: return 'u8'
    return None


def _norm(m):
    if m.startswith('lbz'): return 'lbz'
    if m.startswith('lhz'): return 'lhz'
    if m.startswith('lha'): return 'lha'
    return m


@functools.lru_cache(None)
def describe(flash, entry):
    ins = []
    for i in MD.disasm(flash[entry:entry + 0x400], entry):
        ins.append(i)
        if i.mnemonic == 'blr': break
    copies = {}          # reg -> arg reg it was copied from at entry
    inputs, axtype, posstop = [], [], []
    seg_loads = []; inner = None; prev = None; tail_loads = []
    for k, i in enumerate(ins):
        m, o = i.mnemonic, _ops(i)
        if m == 'addi' and len(o) == 3 and o[2] == '0' and o[1] in ('r3', 'r4', 'r5', 'r6', 'r7', 'r8', 'r9', 'r10'):
            if o[0] not in copies: copies[o[0]] = copies.get(o[1], o[1])
        if m == 'cmpw' and len(inputs) == len(posstop):
            r = o[-1]
            inputs.append(copies.get(r, r))
        if m in ('lbz', 'lbzx', 'lbzu', 'lhz', 'lhzx', 'lhzu', 'lha', 'lhax', 'lhau', 'extsb'):
            seg_loads.append(_norm(m))
        if prev is not None and prev.mnemonic == 'slwi' and _ops(prev)[0] == 'r12' and _ops(prev)[2] == '0x10' and m == 'add' and 'r12' in o[1:]:
            posstop.append((i.address + 4, int(o[0][1:])))
            # the first loads of the segment include the count loads of inline records (lbz/lhz 0(r3));
            # the breakpoint type is decided by the compare loads (all of the same kind)
            axtype.append(ltype(seg_loads)); seg_loads = []
        if m == 'bl':
            inner = int(i.op_str, 16)
        prev = i
    tail_loads = seg_loads
    if inner is not None:
        il = []
        for i in MD.disasm(flash[inner:inner + 0x100], inner):
            if i.mnemonic == 'blr': break
            if i.mnemonic in ('lbz', 'lha', 'lhz', 'extsb', 'lbzx', 'lhax', 'lhzx'): il.append(_norm(i.mnemonic))
        dtype = ltype(il)
    else:
        dtype = ltype(tail_loads)
    inputs = inputs[:len(posstop)]
    return dict(entry=entry, inputs=inputs, axtype=axtype, posstop=posstop, dtype=dtype, inner=inner)
