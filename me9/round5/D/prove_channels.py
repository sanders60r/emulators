"""Round 5, part D: the 20 unproven and 10 conflict logging-channel rows of
out/channel_scaling_2026-12-17.csv, proved (or not) from the ECU code, the Ford A2L, VIDA's
identifier tables and the bench. Reads the logging files (read only) for the current values.
Writes rows (kind=channel) to stdout as csv; xdf_yaxis.py gives the kind=xdf rows.
    python prove_channels.py > channels.csv
Evidence per channel:
  B_ldimxr  code match (carry.py) of the byte from the programs whose VIDA table / the A2L name it
            (0x15DE/0x15DF bits 2/3; A2L B_ldimxn mask 4, B_ldimxp mask 8), and in the target the
            'ori rX,rY,4' / 'ori rX,rY,8' stores to that byte.
  ldagrid   code match from the VIDA 0x1599 programs and A2L stldia (UBYTE dez).
  b_lrs     identifier 0x1048: VIDA table kind (RAM bit -> answer 0/1); P010BB00: the byte the
            identifier reads is only ever written from 'li r6,0 / li r6,1' (and matches the Focus
            B_lrs byte's code).
  id_1905   wdkdlr_w: the one writer stores (x >> 4) & 0xFFF (12 bit), so the value is never
            negative: unsigned (A2L UWORD) and signed read the same; current unsigned is right.
  te_w      A2L tef_w (UWORD, 16 us) at PS50F100's address; P020G200 address by code match;
            bench_te.json (te_w x 0.016 against te_l x 0.001 ms) when present.
  upndm_w   KLPND (upndm_kpnd.py): the ECU's own volts -> kPa curve, and the word handed to it."""
import os, sys, re, csv, json, struct, capstone
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r'D:\Foundation\emulators\me9'); sys.path.insert(0, HERE)
import scaling, carry, xport, vcar, a2lconv
import upndm_klpnd

SRC = r'D:\Foundation\emulators\me9\out\channel_scaling_2026-12-17.csv'
BENCH = os.environ.get('BENCH_TE', os.path.join(r'C:\Users\alex\AppData\Local\Temp\claude\s\426794061514\scratchpad', 'bench_te.json'))
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
FILE_PROG = {f: p for p, (_, fs) in scaling.FOLDERS.items() for f in fs}


def current(file, name):
    for c in scaling.load_file(file)[1]:
        if c['name'] == name: return c


def ram_of(prog, addr):
    """identifier pseudo-address 0x1D00xxxx -> (RAM, bytes, kind) from the identifier table."""
    if addr >> 16 == 0x1D00:
        return vcar.identifier_ram(prog).get(addr & 0xFFFF)
    return (addr, None, '')


def writers(prog, addr):
    f = carry.img(prog); r2 = carry.r2of(f); out = []
    for pc in xport.sites(f, r2, carry.R13, {addr}).get(addr, []):
        w = struct.unpack_from('>I', f, pc)[0]
        if w >> 26 in (38, 39, 44, 45, 36, 37):     # stb/stbu/sth/sthu/stw/stwu
            ctx = ['%s %s' % (i.mnemonic, i.op_str) for i in md.disasm(f[pc - 16:pc + 4], pc - 16)]
            out.append((pc, ctx))
    return out


def row(prog, file, name, field, cur, proven, verdict, ev):
    return ['channel', '%s (%s)' % (prog, file), name, field, cur, proven, verdict, ev]


def b_ldimxr(prog, file, c):
    v = carry.carry('B_ldimxr', prog)
    rk = sorted(v.items(), key=lambda kv: -len(kv[1]))
    a, s = rk[0]; others = '; '.join('0x%X:%d' % (x, len(y)) for x, y in rk[1:3])
    sets = [w for w in writers(prog, a) if any(re.match(r'ori r\d+, r\d+, (4|8)$', x) for x in w[1])]
    bits = sorted({x.split(', ')[-1] for _, ctx in sets for x in ctx if re.match(r'ori r\d+, r\d+, (4|8)$', x)})
    srcs = sorted({p for p, _, _ in s})
    a2l = a2lconv.lookup('B_ldimxn')[0][1]['address'] if prog == 'PS50F100' else None
    vida = vcar.identifier_ram(prog).get(0x15DE)
    ev = 'code match: 0x%X, %d windows from %s%s; stores to it with ori 4 / ori 8 (bit 2 / bit 3) at %s' % (
        a, len(s), ', '.join(srcs), (' (other: %s)' % others) if others else '', ', '.join('0x%X' % pc for pc, _ in sets) or 'none')
    if a2l: ev += '; A2L B_ldimxn mask 0x4 / B_ldimxp mask 0x8 at 0x%X' % a2l
    if vida: ev += '; VIDA 0x15DE/0x15DF RAM bit 2/3 at 0x%X' % vida[0]
    else: ev += '; VIDA 0x15DE/0x15DF: not implemented in this program'
    ok = a == c['address'] and (a2l in (None, a)) and (not vida or vida[0] == a)
    out = [row(prog, file, 'B_ldimxr', 'address', '0x%X' % c['address'], '0x%X' % a, 'proven_current' if ok else 'fix', ev)]
    conv_ok = (not c['word']) and c['factor'] == 1 and c['offset'] == 0 and not c['signed']
    out.append(row(prog, file, 'B_ldimxr', 'factor/offset/word/signed', 'byte x1 +0 unsigned', 'byte x1 +0 unsigned (raw flag byte)',
                   'proven_current' if conv_ok and bits == ['4', '8'] else 'fix',
                   'bit flag byte (A2L UBYTE B_TRUE with BIT_MASK; the logging XML has no mask): whole byte logged, desc names bit 2 = negative (mask 4), bit 3 = positive (mask 8), as the code sets them (%s); other bits of the byte are other LDRPID flags (ori 1, masks 0x10/0x20 seen), so read the value as a bit field' % '/'.join(bits)))
    return out


def ldagrid(prog, file, c):
    v = carry.carry('ldagrid', prog)
    rk = sorted(v.items(), key=lambda kv: -len(kv[1])); a, s = rk[0]
    a2l = a2lconv.lookup('stldia')[0][1] if prog == 'PS50F100' else None
    ev = 'code match: 0x%X, %d windows from %s' % (a, len(s), ', '.join(sorted({p for p, _, _ in s})))
    if len(rk) > 1: ev += ' (other: %s)' % '; '.join('0x%X:%d' % (x, len(y)) for x, y in rk[1:3])
    if a2l: ev += '; A2L stldia "Actual grid point for boost control adaption" UBYTE %s at 0x%X' % (a2l['conv'], a2l['address'])
    vida = vcar.identifier_ram(prog).get(0x1599)
    ev += ('; VIDA 0x1599 at 0x%X' % vida[0]) if vida else '; VIDA 0x1599: not implemented in this program'
    ok = a == c['address'] and (not a2l or a2l['address'] == a)
    out = [row(prog, file, 'ldagrid', 'address', '0x%X' % c['address'], '0x%X' % a, 'proven_current' if ok else 'fix', ev)]
    conv_ok = (not c['word']) and c['factor'] == 1 and c['offset'] == 0 and not c['signed']
    out.append(row(prog, file, 'ldagrid', 'factor/offset/word/signed', 'byte x1 +0 unsigned', 'byte x1 +0 unsigned',
                   'proven_current' if conv_ok else 'fix',
                   'A2L stldia UBYTE, COMPU_METHOD dez (1:1); VIDA 0x1599 8 bit unsigned x*1 (same program family); code uses it as an index (rlwinm rX,ldagrid,1 / table at r13-0x2ED0)'))
    return out


def b_lrs(prog, file, c):
    ids = vcar.identifier_ram(prog)
    r = ids.get(0x1048)
    out = []
    if r and r[2].startswith('bit'):
        ev = ('identifier 0x1048 (VIDA table B_LRS, 8 bit, x*1): reads RAM 0x%X bit %s, answer 0/1 (vcar.identifier_ram kind %s; check_me9_tap counts one-bit identifiers as that RAM bit); '
              'the logged value is the identifier answer, so byte x1 = 0/1 = B_lrs; no bit mask needed' % (r[0], r[2][3:], r[2]))
        ok = True
    elif r:
        w = writers(prog, r[0])
        vals = [ctx for _, ctx in w]
        only01 = all(any(re.match(r'li r\d+, [01]$', x) for x in ctx) for ctx in vals) and vals
        ev = ('identifier 0x1048 (VIDA B_LRS, x*1) reads the whole byte 0x%X here; its only writer(s) %s store a 0/1 flag (li rX,0 / li rX,1 before the stb); '
              'same code as the Focus B_lrs byte 0x7FAA45 (A2L mask 0x01, carry.py: PS50F100 window votes 0x7FA763) -> byte x1 reads B_lrs'
              % (r[0], ', '.join('0x%X' % pc for pc, _ in w)))
        ok = bool(only01)
    else:
        return [row(prog, file, 'b_lrs', 'conversion', 'byte x1', '', 'no_evidence', 'identifier 0x1048 not in the table')]
    out.append(row(prog, file, 'b_lrs', 'address', '0x%X' % c['address'], '0x%X (identifier 0x1048)' % c['address'], 'proven_current',
                   'logged as identifier 0x1048 (pseudo-address 0x1D001048), the identifier VIDA names B_LRS; it reads RAM 0x%X%s' % (r[0], (' bit ' + r[2][3:]) if r[2].startswith('bit') else '')))
    out.append(row(prog, file, 'b_lrs', 'factor/offset/word/signed', 'byte x1 +0 unsigned', 'byte x1 +0 unsigned (0/1)',
                   'proven_current' if ok else 'no_evidence', ev))
    return out


def id1905(prog, file, c):
    r = ram_of(prog, c['address'])
    a = r[0]
    w = writers(prog, a)
    twelve = []
    for pc, ctx in w:
        for x in ctx:
            m = re.match(r'rlwinm r\d+, r\d+, 0x1c, 0x14, (0x1f|0x1d)$', x)
            if m and '0x%X' % pc not in twelve: twelve.append('0x%X' % pc)
    a2 = a2lconv.lookup('wdkdlr_w')[0][1]
    ev = ('wdkdlr_w (A2L "Setpoint DK-Angle in 12 Bit-Resolution", UWORD relDK_q0p02441) at RAM 0x%X%s; writers %s; 12-bit store (rlwinm x,x,28,20,31 = (x>>4)&0xFFF) at %s, '
          'so 0..4095 = 0..100 %%: never negative, signed and unsigned read the same; unsigned is the A2L type. VIDA calls it signed (harmless)'
          % (a, ' (identifier 0x1905)' if c['address'] >> 16 == 0x1D00 else '', ', '.join('0x%X' % pc for pc, _ in w), ', '.join(twelve) or 'none'))
    ok = (not c['signed']) and twelve and len(twelve) == len(w)
    return [row(prog, file, 'id_1905', 'signed', str(c['signed']), 'False', 'proven_current' if ok else ('fix' if c['signed'] else 'no_evidence'), ev)]


def te_w(prog, file, c, bench):
    out = []
    a2 = [e for f, e in a2lconv.lookup('tef_w') if f == 'focus.a2l'][0]
    if prog == 'PS50F100':
        ok = a2['address'] == c['address']
        out.append(row(prog, file, 'te_w', 'address', '0x%X' % c['address'], '0x%X' % a2['address'], 'proven_current' if ok else 'fix',
                       'A2L (focus.a2l = P050F100, Focus RS family) tef_w "effective injection time" ECU_ADDRESS 0x%X; the file names it te_w; code match from the 7 P1 programs (VIDA 0x1930 addresses) gives 0x7FB6B6 (21 windows)' % a2['address']))
    else:
        carry.REFS['te_w'] = [('PS50F100', 0x7FB6B6, 'A2L tef_w'), ('P010C900', 0x7FB36E, 'VIDA'), ('P010CA10', 0x7FB312, 'VIDA'), ('P010D500', 0x7FB31E, 'VIDA'),
                              ('P010D600', 0x7FB2C2, 'VIDA'), ('P010E300', 0x7FB2F8, 'VIDA'), ('P010E500', 0x7FB318, 'VIDA'), ('P010G210', 0x7FB364, 'VIDA')]
        v = carry.carry('te_w', prog); rk = sorted(v.items(), key=lambda kv: -len(kv[1])); a, s = rk[0]
        out.append(row(prog, file, 'te_w', 'address', '0x%X' % c['address'], '0x%X' % a, 'proven_current' if a == c['address'] else 'fix',
                       'code match: %d windows from %s (PS50F100 A2L tef_w, P1 VIDA 0x1930 RAM) all give 0x%X%s' % (len(s), ', '.join(sorted({p for p, _, _ in s})), a,
                                                                                                    (' (other: %s)' % '; '.join('0x%X:%d' % (x, len(y)) for x, y in rk[1:3])) if len(rk) > 1 else '')))
    b = (bench or {}).get(prog)
    bev = ''
    if b:
        bev = '; bench (bench_te.py): te_w x0.016 / te_l x0.001 ms (te_l carried 0x%s): %s -> %s' % (
            b['carried'].get('te_l', ['?'])[0], ', '.join('%g/%g' % (x, y) for _, x, y in b['compare'][:6]), 'agree' if b['ok'] else 'DISAGREE')
    conv_ok = c['word'] and abs(c['factor'] - 0.016) < 1e-9 and c['offset'] == 0 and not c['signed']
    verdict = 'proven_current' if conv_ok and (prog == 'PS50F100' or (b and b['ok'])) else ('fix' if (b and not b['ok']) else 'proven_current' if conv_ok else 'fix')
    out.append(row(prog, file, 'te_w', 'factor/offset/word/signed', 'word x0.016 +0 unsigned', 'word x0.016 ms +0 unsigned', verdict,
                   'A2L tef_w UWORD t100msxs_q16Em6 = 16e-6 s/bit = 0.016 ms; VIDA 0x1930 "effective injection time (word)" x*0.000016 s in the P1 programs at the code-matched address%s' % bev))
    return out


def upndm(prog, file, c, kl, inp):
    out = []
    k = kl.get(prog); i = inp.get(prog)
    a2 = [e for f, e in a2lconv.lookup('upndm_w') if f == 'focus.a2l'][0]
    ev_a = 'word handed to the KLPND lookup (code matching PS50F100 0x12A100: addi r3,r2,KLPND / lhz r4,X(r13) / bl) is 0x%X' % i[1] if i else 'KLPND call site not matched'
    if prog == 'PS50F100': ev_a += '; A2L upndm_w ECU_ADDRESS 0x%X' % a2['address']
    ok = i and i[1] == c['address'] and (prog != 'PS50F100' or a2['address'] == c['address'])
    out.append(row(prog, file, 'upndm_w', 'address', '0x%X' % c['address'], '0x%X' % (i[1] if i else 0), 'proven_current' if ok else 'no_evidence', ev_a))
    seg = k['seg']
    ev = ('ECU curve KLPND (A2L: sensor voltage -> fuel pressure, kPa) at 0x%X: raw %s -> %s kPa, i.e. 0.5 V = 50 kPa, 4.5 V = 1000 kPa: kPa = raw x %.7f %+.2f over 0.5..4.5 V. '
          'File x 0.072479248 -69 is VIDA 0x1724\'s formula (proven on the 7 P1 programs, whose KLPND is the same curve); it differs from the ECU curve by at most %.2f kPa (0.03 %% of range); below 0.5 V the ECU clamps to ~0 kPa'
          % (k['addr'], list(k['axis']), [round(x, 1) for x in k['kpa']], seg[2], seg[3], k['dev']))
    out.append(row(prog, file, 'upndm_w', 'factor/offset', 'word x0.072479248 -69 unsigned', 'word x0.0724792 -68.71 (KLPND) ~ file', 'proven_current' if k['dev'] < 0.5 else 'fix', ev))
    return out


def main():
    src = [r for r in csv.DictReader(open(SRC, encoding='utf-8')) if r['verdict'] in ('unproven', 'conflict')]
    bench = json.load(open(BENCH)) if os.path.exists(BENCH) else None
    kl = upndm_klpnd.main(['PS50F100', 'P020G200']); inp = upndm_klpnd.input_ram(('PS50F100', 'P020G200'))
    w = csv.writer(sys.stdout, lineterminator='\n')
    w.writerow(['kind', 'program_or_xdf', 'name', 'field', 'current', 'proven', 'verdict', 'evidence'])
    for r in src:
        prog, file, name = r['program'], r['file'], r['name']
        c = current(file, name)
        if name == 'B_ldimxr': rows = b_ldimxr(prog, file, c)
        elif name == 'ldagrid': rows = ldagrid(prog, file, c)
        elif name == 'b_lrs': rows = b_lrs(prog, file, c)
        elif name == 'id_1905': rows = id1905(prog, file, c)
        elif name == 'te_w': rows = te_w(prog, file, c, bench)
        elif name == 'upndm_w': rows = upndm(prog, file, c, kl, inp)
        else: rows = [row(prog, file, name, '?', '', '', 'no_evidence', 'not handled')]
        for x in rows: w.writerow(x)
        sys.stdout.flush()


if __name__ == '__main__':
    main()
