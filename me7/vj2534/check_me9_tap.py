"""python vj2534/check_me9_tap.py log <xml> <csv> <tap> | read <bin> <tap> <start hex>
Byte-for-byte checks of what Antler got over the ME9 cable, against the server's tap.
  log <xml> <csv> <tap>         UDS (62 F3xx) or D2 (E6 F0) log: answers vs RAM, CSV rows vs answers.
                                The xml may be a ModUnlock identifier file (me9_master, me9_ldrpid):
                                the tap then needs the program's identifier table (vcar.identifier_ram).
  read <bin> <tap> <start>      memory read (63 / D2 FB answers): file vs answers, answers vs RAM
A byte of an answer counts as RAM when it equals RAM at the request, at a 1 ms tick between the
request and the answer (22 too: at the request and each 1 ms tick up to the answer), at the first
frame of the answer, at any later frame of it, or (D2
streamed records) at a 1 ms tick of the 40 ms before the first frame: the ECU copies the data
somewhere in that span."""
import sys, json, csv, re, xml.etree.ElementTree as ET
def taps(p): return [json.loads(l) for l in open(p)]
def ram_versions(t):
    """{addr: [bytes ...]} of every snapshot in the record."""
    v = {}
    for a, h in t['ram']: v.setdefault(a, []).append(bytes.fromhex(h))
    for fr in t.get('ram_later_frames', []) + t.get('ram_since_request', []):
        for (a, _), h in zip(t['ram'], fr): v[a].append(bytes.fromhex(h))
    for a, h in t.get('ram_at_request', []): v.setdefault(a, []).append(bytes.fromhex(h))
    for h in t.get('ram_between', []):
        if t['ram']: v[t['ram'][0][0]].append(bytes.fromhex(h))
    for fr in t.get('ram_last_40ms', []):
        if len(fr) == len(t['ram']):
            for (a, _), h in zip(t['ram'], fr): v[a].append(bytes.fromhex(h))
    return v
def ram_versions_list(t):
    """ram_versions by block index, for records whose blocks may share an address."""
    v = [[bytes.fromhex(h)] for _, h in t['ram']]
    for fr in t.get('ram_later_frames', []) + t.get('ram_last_40ms', []):
        if len(fr) == len(v):
            for k, h in enumerate(fr): v[k].append(bytes.fromhex(h))
    return v
def bytes_ok(got, versions):
    return all(any(len(v) > i and v[i] == b for v in versions) for i, b in enumerate(got))

def params_modunlock(xmlp):
    """A ModUnlock ME9 file (identifiers, <bitlength>, <type>): read with patterns, since these
    files are not well-formed XML ('xmlns i=')."""
    P = []
    for e in re.findall(r'<ECUVariable>(.*?)</ECUVariable>', open(xmlp, encoding='utf-8', errors='replace').read(), re.S):
        g = lambda k, d=None: (re.search(r'<%s>(.*?)</%s>' % (k, k), e, re.S) or [None, d])[1]
        P.append(dict(name=g('name'), ident=int(g('address'), 16), addr=None, size=int(g('bitlength', '8')) // 8,
                      factor=float(g('factor', '1')), offset=float(g('offset', '0')), signed=g('type', '') == 'sig',
                      unit=g('units', ''), mask=0))
    return P

def params(xmlp):
    if '<bitlength>' in open(xmlp, encoding='utf-8', errors='replace').read(): return params_modunlock(xmlp)
    ns = {'v': 'http://www.volvotuners.com'}; P = []
    for e in ET.parse(xmlp).getroot().iter('{http://www.volvotuners.com}ECUVariable'):
        g = lambda k, d=None: (e.find('v:' + k, ns).text if e.find('v:' + k, ns) is not None and e.find('v:' + k, ns).text is not None else d)
        P.append(dict(name=g('name'), addr=int(g('address'), 16), size=2 if g('word', 'false') == 'true' else 1,
                      factor=float(g('factor', '1')), offset=float(g('offset', '0')), signed=g('signed', 'false') == 'true',
                      unit=g('units', ''), mask=int(g('bitmask'), 0) if g('bitmask') else 0))
    if any(p['addr'] >= 0x1D000000 for p in P):          # identifiers (0x1D00xxxx) mixed with addresses:
        for p in P: p['ident'] = p['addr']              # compare block by block, in file order
    return P

def log(xmlp, csvp, tapp):
    P = params(xmlp)
    rows = list(csv.reader(open(csvp))); hdr = rows[0]; rows = rows[1:]
    cols = {}
    byident = P and 'ident' in P[0]
    for i, h in enumerate(hdr[1:], 1):
        if byident:                                         # identifier files: columns in file order
            # "<desc>(<unit>) <name>": the unit is the last parenthesis before the name
            nm = P[i - 1]['name'] or ''
            head = h[:len(h) - len(nm) - 1] if nm and h.endswith(' ' + nm) else h
            P[i - 1]['name'] = i; cols[i] = (i, re.match(r'.*\(([^()]*)\)', head).group(1)); continue
        m = re.match(r'.*\((.*)\) (\S+)$', h); cols[m.group(2)] = (i, m.group(1))
    uds = {}; badlist = []
    recs = []; nblocks = 0; badblocks = 0; exact = 0; bitn = [0]; other = {}
    for t in taps(tapp):
        a = bytes.fromhex(t['ans']); req = bytes.fromhex(t['req'])
        if not t['ram']: continue
        if a[:1] == b'\x62' and req[:1] == b'\x22':                 # UDS: 62 (DID data)*, blocks in DID order
            blocks = t['ram']; o = 1; vals = {}; bi = 0
            dids = [req[i:i + 2] for i in range(1, len(req), 2)]
            # blocks of all defined DIDs in definition order; walk them against the answer
            # each DID's data is a run of whole blocks: find the split (at block boundaries only, so
            # data that happens to hold the next DID's bytes cannot end a DID early)
            sizes = [len(h) // 2 for _, h in blocks]
            def split(k, o, bi):
                if k == len(dids): return [] if bi == len(blocks) and o == len(a) else None
                if a[o:o + 2] != dids[k]: return None
                o += 2
                for take in range(0, len(blocks) - bi + 1):
                    if take: o += sizes[bi + take - 1]
                    r = split(k + 1, o, bi + take)
                    if r is not None: return [take] + r
                return None
            takes = split(0, 1, 0)
            assert takes is not None, 'DID split'
            for d, n_ in zip(dids, takes):
                o += 2
                for _ in range(n_):
                    ad, h = blocks[bi]; n = len(h) // 2
                    vals[ad] = a[o:o + n]; o += n; bi += 1
        elif a[:5] == b'D2 \xe6\xf0':                               # D2 record: E6 F0 00 data
            blocks = t['ram']; total = sum(len(h) // 2 for _, h in blocks)
            if len(a) - 3 < total + 3: continue
            data = a[-total:]; o = 0; vals = {}
            if byident and len(blocks) == len(P):           # identifier k is the k-th block (vcar Tap)
                kinds = t.get('kinds') or [''] * len(blocks)
                V = ram_versions_list(t)
                for k, (p, (ad, h)) in enumerate(zip(P, blocks)):
                    n = len(h) // 2; got = data[o:o + n]; o += n; p['addr'] = k; vals[k] = got
                    kind = kinds[k]; nblocks += 1
                    if kind == '':
                        if got == V[k][0]: exact += 1
                        if not bytes_ok(got, V[k]): badblocks += 1
                    elif kind.startswith('bit'):
                        b = int(kind[3:]); bitn[0] += 1
                        if not any(len(v) == 1 and got[:1] == bytes([(v[0] >> b) & 1]) for v in V[k]): badblocks += 1
                        else: exact += 1
                    else: other[kind] = other.get(kind, 0) + 1; exact += 1
                recs.append(vals); continue
            for ad, h in blocks: n = len(h) // 2; vals.setdefault(ad, data[o:o + n]); o += n
        else: continue
        V = ram_versions(t)
        for ad, got in vals.items():
            nblocks += 1
            if got == V[ad][0]: exact += 1
            if not bytes_ok(got, V[ad]): badblocks += 1
            if not bytes_ok(got, V[ad]) and len(badlist) < 5: badlist.append((hex(ad), got.hex(), V[ad][0].hex()))
        if a[:1] == b'\x62':                                # a UDS log row takes several 22 reads:
            if uds and set(vals) & set(uds): recs.append(uds); uds = {}   # a DID read again starts the next row
            uds.update(vals); continue
        recs.append(vals)
    if uds: recs.append(uds)
    print('answers %d, channel values in them %d: equal to RAM at the first frame %d, equal to RAM within the answer span %d, not equal %d'
          % (len(recs), nblocks, exact, nblocks - badblocks, badblocks))
    for b in badlist: print('  not equal: address %s answer %s RAM %s' % b)
    if bitn[0] or other:
        print('  of them: one-bit identifiers %d (answer = that RAM bit, counted above); worked out by the ECU, not compared: %s'
              % (bitn[0], other or 'none'))
    def expect(p, b):
        v = int.from_bytes(b, 'big')
        if p['mask']: v &= p['mask']
        if p['signed'] and v >= 1 << (8 * p['size'] - 1): v -= 1 << (8 * p['size'])
        v = v * p['factor'] + p['offset']; i, u = cols[p['name']]
        if u == 'Deg F' and p['unit'] != 'Deg F': v = v * 1.8 + 32
        elif u == 'MPH' and p['unit'].lower() == 'km/h': v /= 1.609344
        return i, v
    j = 0; matched = 0; n = 0; passed = 0; empty = 0
    for r in rows:
        while j < len(recs):
            vals = recs[j]; j += 1
            # an empty cell: a channel the ECU refused, so it has no bytes in the answer either
            if all(p['addr'] in vals for p in P) and all(
                    (r[cols[p['name']][0]] == '' and len(vals[p['addr']]) == 0) or
                    (r[cols[p['name']][0]] != '' and len(vals[p['addr']]) > 0 and
                     abs(float(r[cols[p['name']][0]]) - expect(p, vals[p['addr']])[1]) <= max(1e-9, abs(expect(p, vals[p['addr']])[1]) * 6e-6))
                    for p in P):
                break
            passed += 1
        else:
            print('  row %d: no answer fits' % (matched + 1)); break
        matched += 1; n += sum(1 for p in P if r[cols[p['name']][0]] != ''); empty += sum(1 for p in P if r[cols[p['name']][0]] == '')
    print('csv rows %d: each equal to an answer, in order: %d (values %d); answers passed over %d' % (len(rows), matched, n, passed)
          + ('; empty cells (refused channels) %d' % empty if empty else ''))

def read(binp, tapp, start):
    b = open(binp, 'rb').read(); start = int(start, 16)
    got = {}; nans = 0; badans = 0; firstexact = 0
    for t in taps(tapp):
        a = bytes.fromhex(t['ans'])
        if a[:1] == b'\x63': data = a[1:]
        elif a[:4] == b'D2 \xfb': data = a[3 + 4 + 1:]          # D2 FB addr(3) n(1)? checked below
        else: continue
        if not t['ram']: continue
        ad = t['ram'][0][0]
        if not (start <= ad < start + len(b)): continue
        V = ram_versions(t)[ad]
        if len(data) != len(V[0]): data = a[-len(V[0]):]
        nans += 1
        if data == V[0]: firstexact += 1
        if not bytes_ok(data, V): badans += 1
        got[ad] = data
    filebad = sum(1 for ad, d in got.items() if b[ad - start:ad - start + len(d)] != d)
    covered = sum(len(d) for d in got.values())
    print('file %d bytes; answers %d covering %d bytes; file == answers: %s (%d blocks differ); answers equal to RAM at the first frame %d, within the answer %d, not equal %d'
          % (len(b), nans, covered, filebad == 0, filebad, firstexact, nans - badans, badans))
if sys.argv[1] == 'log': log(*sys.argv[2:5])
else: read(*sys.argv[2:5])
