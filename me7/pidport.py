"""Map template addresses to target addresses through the PID identifier tables."""
import csv
def load(p):
    by_addr, by_id = {}, {}
    for r in csv.DictReader(open(p, encoding='utf-8', errors='ignore')):
        raw = r.get('Resolved Full Address') or r.get('Address') or ''
        try: a = int(raw, 16)
        except ValueError: continue
        bit = r.get('Bit') or ''
        ident = r.get('Identifier') or r.get('PID')
        by_addr.setdefault(a, []).append(ident)
        by_id[ident] = (a, bit, r.get('Name'))
    return by_addr, by_id
def port(addr, tmpl, tgt):
    """Return target address if every identifier at addr in the template agrees in the target."""
    ta, _ = tmpl; _, gi = tgt
    ids = ta.get(addr, [])
    outs = set(gi[i][0] for i in ids if i in gi)
    if len(outs) == 1: return outs.pop(), len(ids)
    return None, len(ids)

def anchors(tmpl, tgt):
    """All (template addr, target addr) pairs the PID tables agree on."""
    out = []
    for a in tmpl[0]:
        p, _ = port(a, tmpl, tgt)
        if p is not None: out.append((a, p))
    return sorted(out)
