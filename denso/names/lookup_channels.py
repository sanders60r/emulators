"""Map-lookup output channels for the Denso logging files (used by build.py).

Input: live_<w>.json from lookups_live.py (the emulator sweep), in the working folder, and
map_names_<w>.json from grid.py (or the older map_names.py) when it exists ({data address: name, ...}: names proven
by their response (grid.py: called directly on a fixed input grid) for tables that have none in the
build's own definition).

A lookup output becomes a channel only when lookups_live marked it proven: the lookup call
ran under the sweep and the writes to that RAM came from inside the call.

Names:
  out_<TABLE>    the table's own name (DAMOS on 1E10/1B10, the XDF's on the 2 MB builds)
  out_<NAME>     a name from map_names_<w>.json (evidence says so)
  Map_<addr> / Curve_<addr>   no name: the table's data address in the image
A second output of the same table gets _2, _3 ... in call order (call PC, then address): the numbers
are this build's own and need not match between builds; the description gives the call and its inputs.

XDF entries named like RAM variables (Scm_Ne, Rcm_..., Ris_...: three letters, the second and
third lower case) label an axis, not the table, so they do not name the output.

Curated files get only named, varying outputs whose name says boost, knock, ignition, load
limit, lambda or torque, at most CURATED_MAX per build (CURATED_MAX_2MB on the 2 MB builds: their curated files
are far under the 260-channel cap, and the grid names gave them more named outputs).
"""
import json, os, re

UNNAMED = re.compile(r'^(BH10 (curve|map)|Denso (curve|map|array) #|unk_)')
AXIS = re.compile(r'^[A-Z][a-z]{2}_')
CURATED_MAX = 40
CURATED_MAX_2MB = 60
PRIO = [r'BOOST|BAP|_PRES|BSTR|WG|WASTE', r'KNOCK|KNK|KC_', r'ESA|(?<!S)IGN|SPARK|MBT|_SA_|^out_TSA|^out_MSA',
        r'TRGLOAD|MAXLOAD|LOADLIM|LDLIM', r'LAMBDA|AFR|A/F|EQR', r'TRQ|TORQ']


def _sym(table):
    """The table's own name, or '' when it has none."""
    if not table or UNNAMED.match(table): return ''
    sym, _, desc = table.partition(' - ')
    sym = sym.strip()
    if not sym: sym = desc.strip()
    if AXIS.match(sym): return ''
    sym = re.sub(r'\s*@[0-9A-Fa-f]+$', '', sym)
    sym = re.sub(r'\s+\d+x\d+$', '', sym)
    sym = re.sub(r'[^A-Za-z0-9_]+', '_', sym).strip('_')
    return sym


def channels(w, have_addrs, used_names, two_mb, ram_names=None):
    """(curated additions, full additions): channel tuples in build.py's format. ram_names: {address: channel
    name} of the build's other channels, to name the lookup inputs in the description."""
    RN = ram_names or {}
    def inp(v): return re.sub(r'RAM_([0-9A-F]{8})', lambda m: RN.get(int(m.group(1), 16), m.group(0)), v)
    fn = 'live_%s.json' % w
    if not os.path.exists(fn): return [], []
    R = json.load(open(fn)); rows = R['rows'] if isinstance(R, dict) else R
    MN = json.load(open('map_names_%s.json' % w)) if os.path.exists('map_names_%s.json' % w) else {}
    seen = set(have_addrs); used = set(used_names); full = []; per = {}
    for r in sorted((r for r in rows if r['proven']), key=lambda r: (int(r['call_pc'], 16), int(r['out_ram'], 16))):
        a = int(r['out_ram'], 16)
        if a in seen or (two_mb and a % 4): continue
        seen.add(a)
        sym = _sym(r['table']); how = 'the table name in the build definition'
        if not sym and r['data'] in MN:
            sym = MN[r['data']]['name']; how = ('grid.py: ' if 'grid' in MN[r['data']]['why'] else 'map_names.py: ') + MN[r['data']]['why']
        base = 'out_' + sym if sym else ('Map_' if r['kind'] == 'map' else 'Curve_') + r['data'][2:].upper().zfill(6)
        per[base] = per.get(base, 0) + 1
        nm = base if per[base] == 1 else '%s_%d' % (base, per[base])
        while nm in used: nm += '_'
        used.add(nm)
        ax = ', '.join('%s: %s' % (k, inp(r[k + '_input'])) for k in ('x', 'y') if r.get(k + '_input'))
        head = '%s output, call %s (%s)' % (r['kind'], r['call_pc'], ax or 'inputs not traced')
        what = (r['table'].partition(' - ')[2] or r['table']) if sym else 'no name; data %s' % r['data']
        desc = head + ' - ' + what
        const = r['distinct'] <= 1
        ev = ('emulator sweep (lookups_live.py): the %s lookup at PC %s (data %s) ran %d times; its result is written here from PC %s; '
              'over crank, idle and 1500-5000 rpm with every analog input swept, the value ran %.6g to %.6g%s; name: %s'
              % (r['kind'], r['call_pc'], r['data'], r['ran'], r['last_pc'], r['float_min'], r['float_max'],
                 ' (it did not change)' if const else ' (%d distinct)' % r['distinct'], how if sym else 'none known, the data address'))
        full.append(((nm, a, 32, 'float', 1, 0, '', 3, desc[:200], ev, 1), sym, const))
    cur = []
    for pat in PRIO:
        for c, sym, const in full:
            if sym and not const and re.search(pat, c[0], re.I) and c not in cur and len(cur) < (CURATED_MAX_2MB if two_mb else CURATED_MAX):
                cur.append(c)
    return cur, [c for c, _, _ in full]
