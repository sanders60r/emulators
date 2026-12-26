"""didsent2.py for the 2 MB builds (ecu2a: SH-2A RAM 0xFFF80000-0xFFF9FFFF, its stacks).
Sentinel oracle, narrowed: the handler builds the answer in a stack buffer (the 0x62 byte is
written there first). For each write of answer data into that buffer, the non-stack RAM reads
just before it are the candidates; those bytes are then set to unique values (two rounds) and an
answer byte that follows them in both rounds is a copy of that RAM byte. -> didsent_<w>.json
Here the sentinel bytes stay below 0x80 (groups of 40, rounds 0x11+i and 0x41+i): some 2 MB handlers
answer a stand-in value when a signed RAM value is negative, so 0x91+i would hide the copy."""
import sys, json; from ecu2a import Ecu, is_var, is_stack, RAM
w = sys.argv[1]; only = sys.argv[2:]
dids = json.load(open('dids_%s.json' % w))['dids']
def boot():
    e = Ecu(w); e.run_ms(2000); e.drain(); e.ask([0x10, 0x03], phys=True); return e
e = boot(); out = {}; n = 0
import os
if not only and os.path.exists('didsent_%s.json' % w): out = json.load(open('didsent_%s.json' % w))
todo = [(d, hx) for d, hx in sorted(dids.items()) if 0 < len(hx) // 2 <= 64 and not d.startswith('F1')]
if only: todo = [t for t in todo if t[0] in only]
def stk(a): return is_stack(a)
for d, hx in todo:
    n += 1
    if d in out: continue
    if n % 80 == 0: e = boot()
    req = [0x22, int(d, 16) >> 8, int(d, 16) & 0xFF]
    e.cpu.trace_on(RAM[0], RAM[1], cap=1 << 21)
    a0 = e.ask(req, phys=True, step=0.5)
    tr, _ = e.cpu.trace_off()
    if not a0 or a0[0] != 0x62:
        if not e.ask([0x3E, 0x00], phys=True): e = boot()
        out[d] = {'len': None}; continue
    L = len(a0) - 3
    i62 = next((i for i, t in enumerate(tr) if t[3] and (t[2] & 0xFF) == 1 and t[4] == 0x62 and stk(t[1])
                and i + 1 < len(tr)), None)
    cand = []
    if i62 is not None:
        did = int(d, 16)
        jd = max((i for i in range(max(0, i62 - 400000), i62) if tr[i][3] and tr[i][4] == did), default=None)
        if jd is not None:
            wrote = set()                     # the handler's own buffers (written, then read back): not sources
            for u in tr[jd:i62]:
                if u[3]: wrote.update(range(u[1], u[1] + (u[2] & 0xFF)))
            for u in tr[jd:i62]:
                if not u[3] and is_var(u[1]) and u[1] not in wrote:
                    for k in range(u[2] & 0xFF):
                        if u[1] + k not in cand: cand.append(u[1] + k)
    owner = {}
    for g in range(0, len(cand), 40):
        grp = cand[g:g + 40]
        saved = {b: e.ram(b, 1)[0] for b in grp}
        res = [e.ask(req, phys=True, step=0.5, hold=[(b, 1, base + i) for i, b in enumerate(grp)]) for base in (0x11, 0x41)]
        for b, v in saved.items(): e.put(b, 1, v)
        if not all(r and r[0] == 0x62 and len(r) == len(a0) for r in res): continue
        for off in range(L):
            i = res[0][3 + off] - 0x11
            if 0 <= i < len(grp) and res[1][3 + off] == 0x41 + i: owner[off] = grp[i]
    fields = []
    for off in range(L):
        if off not in owner: continue
        if fields and fields[-1][0] + fields[-1][2] == off and fields[-1][1] + fields[-1][2] == owner[off]: fields[-1][2] += 1
        else: fields.append([off, owner[off], 1])
    out[d] = {'len': L, 'ans': a0[3:].hex(), 'cand': len(cand), 'cover': len(owner), 'fields': [[f[0], '%08X' % f[1], f[2]] for f in fields]}
    if n % 25 == 0:
        print(n, len(todo), d, out[d]['cover'], L, flush=True)
        if not only: json.dump(out, open('didsent_%s.json' % w, 'w'), indent=0)
if not only: json.dump(out, open('didsent_%s.json' % w, 'w'), indent=0)
else: print(json.dumps(out))
full = sum(1 for v in out.values() if v.get('len') and v['cover'] == v['len'])
print(w, len(out), 'fully copied', full, 'partly', sum(1 for v in out.values() if v.get('len') and 0 < v['cover'] < v['len']))
