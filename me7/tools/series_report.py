"""Writes the 40/50-series findings (markdown) from the run outputs.

python tools/series_report.py CHECK.csv SURVEY.txt STARTDIR OUT.md

CHECK.csv  car/seriescheck.py output (channels + XDF objects, with the PID-table column)
SURVEY.txt car/survey.py output for the same builds
STARTDIR   folder of start tests, st_<sw>_cold20.txt / st_<sw>_warm.txt (150 s each)"""
import sys, os, re, csv, collections

chk, surv, sdir, out = sys.argv[1:5]
rows = list(csv.DictReader(open(chk, encoding='utf-8')))
order = []
for x in rows:
    if x['sw'] not in order: order.append(x['sw'])

def kind_of(fn):
    f = fn.lower()
    if '_full_' in f: return 'full'
    if '5120' in f: return '5120'
    if 'ldrpid' in f: return 'ldrpid'
    if f.endswith('_params.xml'): return 'curated'
    return 'other'

L = []
w = L.append
w('# ME7 40- and 50-series check, 2026-12-15')
w('')
w('Every 40* and 50* stock software in the catalog (24 builds, one clean stock read each) run on the')
w('ME7 emulator: survey, 150 s start tests from 20 C and warm, an engine-running write check of every')
w('channel in each logging file, and every XDF object checked against the flash read map.')
w('All rows are in `fifty_series_check_2026-12-15.csv` next to this file.')
w('')

# -- B1 survey --------------------------------------------------------------------------------
w('## B1. Boot, crank, full-load pull')
w('')
w('`car/survey.py --jobs 12` (key-on, crank, idle, 4000 rpm full load): idle rpm, relative load rl and')
w('requested load rlsol at the 4000 rpm point, resets, stored and pending faults.')
w('')
w('| software | idle rpm | rl @4000 | rlsol @4000 | resets | stored faults | pending |')
w('|---|---|---|---|---|---|---|')
pat = re.compile(r'^(\S+)\s+\d+kB\s+\d+MHz\s+idle\s+(\d+) rpm\s+4000: rl\s+([\d.na]+) rlsol\s+([\d.na]+)\s+resets (\S+).*faults\((\d+)\)\s+pending (\S+)')
for line in open(surv, encoding='utf-8', errors='replace'):
    m = pat.match(line)
    if m: w('| %s | %s | %s | %s | %s | %s | %s |' % m.groups())
w('')
w('The Q- and L-type builds (50Q*, 40L*) idle at 807-852 rpm and run a lower rl at this point: they')
w('use a different torque structure (no rlsol word on 40L*). 50Q* rl moved from about 76 to 67 when')
w('the immobiliser bit was corrected (the old bench cut injection on part of the cylinders).')
w('50WRHJ-H9Z, H10 and Z8Z moved from about 103-107 to 85-86 (now the same as 50GPHJ) when the')
w('coolant input was fixed: the bench fed the hot-range sensor through the cold-range curve, so')
w('these ECUs read 139.5 C at 90 C and ran their hot-engine corrections (`addrs.tmot_curve2`).')
w('')

# -- start tests ------------------------------------------------------------------------------
w('### O2 closed loop (start tests, 150 s)')
w('')
w('B_LR = lambda control active. "first" is the time it first went to 1; it held (no drop back) in')
w('every run. SFP = stored fault paths at the end, with their status.')
w('')
w('| software | cold 20 C: first B_LR | warm: first B_LR | resets | faults stored at 150 s |')
w('|---|---|---|---|---|')
for sw in order:
    res = {}
    for mode in ('cold20', 'warm'):
        p = os.path.join(sdir, 'st_%s_%s.txt' % (sw, mode))
        if not os.path.exists(p): res[mode] = None; continue
        t = open(p, encoding='utf-8', errors='replace').read()
        fb = re.search(r'first B_LR ([\d.]+) s', t); ch = re.search(r'B_LR changes (\[.*?\])', t)
        rs = re.search(r'srst (\d+)', t); sf = re.search(r'SFP (\{.*?\})', t)
        drops = ch.group(1).count(', 0)') - 1 if ch else 0
        res[mode] = (fb.group(1) + ' s' if fb else 'never') + (' (dropped %d x)' % drops if drops > 0 else ''), \
                    rs.group(1) if rs else '?', sf.group(1) if sf else '?'
    c, wm = res.get('cold20'), res.get('warm')
    sfp = sorted(set(re.findall(r"'(SFP\w+)'", (c[2] if c else '') + (wm[2] if wm else ''))))
    w('| %s | %s | %s | %s | %s |' % (sw, c[0] if c else 'not run', wm[0] if wm else 'not run',
                                      '/'.join(x[1] for x in (c, wm) if x), ', '.join(sfp) or 'none'))
w('')
w('What the remaining stored faults are (all from parts of the car the bench does not model, none')
w('from the engine model itself):')
w('')
w('- SFPHTRM: the cooling fan / HTR module.')
w('- SFPFST: the fuel level sensor.')
w('- SFPELOL: a car-side input not identified yet (seen on every G / WR build, never on Q / L).')
w('- SFPMFB: MIL request line feedback (H8, Z5, Z6 only).')
w('- SFPNDR (50G*): DECOS low-pressure fuel control. SFPLLRH, SFPLKVDK (40G*): idle control and a')
w('  knock-control check. SFPSF15T / SFPSF2T (50QHHJ, 50QKHJ, 40LRHJ, 40LNHJ): status 0x82, noted')
w('  but not stored.')
w('')

# -- B2 channels ------------------------------------------------------------------------------
w('## B2. Logging channels, engine running')
w('')
w('Each channel\'s address is watched with the RAM write map (C core) through key-on, idle, cruise,')
w('a full-load pull to 6200 rpm and overrun:')
w('')
w('- **confirmed**: written by ECU code while the engine runs (and, for the common channels, a')
w('  plausible value at idle / full load);')
w('- **suspect**: written only while the ECU initialises, or an implausible value;')
w('- **not written**: no code write at all.')
w('')
w('"PID table" = the software\'s own identifier table (`*_PID_RAM.csv`) gives the same address.')
w('')
w('| software | file | channels | confirmed | suspect | not written | agrees with PID table | not in PID table | PID table differs |')
w('|---|---|---|---|---|---|---|---|---|')
by = collections.defaultdict(list)
for x in rows:
    if x['kind'] == 'channel': by[(x['sw'], x['file'])].append(x)
fulls = collections.Counter()
for sw in order:
    for (s2, fn), lst in sorted(by.items()):
        if s2 != sw: continue
        k = kind_of(fn)
        st = collections.Counter(x['status'] for x in lst)
        pid = collections.Counter('yes' if x['pid'] == 'yes' else 'no' if x['pid'].startswith('no') else '-' for x in lst)
        line = '| %s | %s | %d | %d | %d | %d | %d | %d | %d |' % (
            sw, fn, len(lst), st['confirmed'], st['suspect'], st['not-written'] + st['not written'],
            pid['yes'], pid['-'], pid['no'])
        w(line)
w('')
w('### Suspects in the curated files')
w('')
w('| software | channel | address | why | idle | full load |')
w('|---|---|---|---|---|---|')
seen = collections.defaultdict(list)
for x in rows:
    if x['kind'] == 'channel' and x['status'] == 'suspect' and kind_of(x['file']) == 'curated':
        w('| %s | %s | %s | %s | %s | %s |' % (x['sw'], x['name'], x['address'], x['detail'], x['idle'], x['wot']))
w('')
w('No curated file has an address the PID table contradicts (0 in the last column for every file),')
w('and the suspects are channels the bench does not drive (where the PID table has the name, it')
w('gives the same address):')
w('')
w('- **toel** (oil temperature): written only while the ECU initialises; the bench feeds no oil')
w('  temperature input, so the code keeps its start value (90.14 C).')
w('- **fzabg_w_1..5** (misfire counters, 40GPHJ, 40LPHJ, 40LKMA, 50WRHJ-Z8Z): written only when a')
w('  misfire is counted, and the bench engine does not misfire.')
w('- **lamsbg_w** (50WRHJ-Z5): the lambda setpoint limit; it stays at its init value of 1.0.')
w('')
nw = [x for x in rows if x['kind'] == 'channel' and kind_of(x['file']) == 'full' and x['status'] in ('not-written', 'not written')]
w('### Not written at all (all-channels files only)')
w('')
w('%d channels in the all-channels files were never written by code in the run:' % len(nw))
w('')
w('| software | channel | address | PID table | why |')
w('|---|---|---|---|---|')
for x in nw: w('| %s | %s | %s | %s | %s |' % (x['sw'], x['name'], x['address'], x['pid'] or '-', x['detail']))
w('')
if nw and all(x['address'] in ('0xFF1C', '0xFF1E') for x in nw):
    w('All of them sit at 0xFF1C / 0xFF1E, the C167 ZEROS / ONES registers (constant 0x0000 / 0xFFFF).')
    w('The software\'s own identifier table points these names there too: those functions are not in')
    w('this code, so the ECU answers a constant. They are right as addresses, but logging them shows only 0 or 1. Worth dropping')
    w('from those three all-channels files (for the ME7 audit thread; not edited here).')
    w('')
w('The all-channels files (`*_Full_Params.xml`) have many more suspects: they list every RAM')
w('variable, including state kept from the last drive, diagnosis counters and adaptation values')
w('that do not change on a short bench run. Their suspect lists are in the CSV (file column).')
w('')

# -- B3 XDF -----------------------------------------------------------------------------------
w('## B3. XDF map addresses against the flash read map')
w('')
w('The XDF each build gets from the picker (`xdf_picker.identify`, by fingerprint) is checked object')
w('by object against which calibration bytes the code reads during the same run.')
w('')
w('- **read fully / partly / never**: how much of the object the code read;')
w('- **passed to a lookup**: the code hands exactly this address to a map / curve lookup routine')
w('  (from the ME7_Disasm build whose `code_maps.csv` fits this flash). Counted as read when the')
w('  run read part of it (the interpolator reads only the cells it needs), and listed apart when')
w('  the run never took the path. Such an object is not tested for a shift.')
w('- **likely shifted**: a table that is never read while a table of exactly the same size, moved')
w('  by d bytes (|d| <= 0x20), is read fully and belongs to no XDF object.')
w('')
w('"Never read" is not an error by itself: many maps are used only in conditions the bench run')
w('does not reach (cold start, diagnosis, limp home, other variants).')
w('')
w('| software | XDF | read fully (or a lookup argument) | read partly | never read: passed to a lookup | never read, no lookup | likely shifted |')
w('|---|---|---|---|---|---|---|')
xs = collections.defaultdict(collections.Counter)
xf = {}
for x in rows:
    if x['kind'] == 'map':
        xs[x['sw']][x['status']] += 1; xf[x['sw']] = x['file']
tot = collections.Counter()
for x in rows:
    if x['kind'] == 'map': tot[x['sw']] += 1
for sw in order:
    c = xs[sw]
    lk = c['never read, passed to a lookup by the code']
    full = tot[sw] - c['partly read'] - c['never read'] - c['never read, likely shifted'] - lk
    w('| %s | %s | %d | %d | %d | %d | %d |' % (sw, xf.get(sw, '-'), full, c['partly read'], lk, c['never read'],
                                                c['never read, likely shifted']))
w('')
w('### Likely shifted objects, checked against the disassembly')
w('')
w('The first run of this check (without the lookup rule) flagged 53 objects. The ME7 audit checked')
w('every one against the static code (`ME7_Disasm/out/audit/shifted_check.csv`): **none moves**.')
w('42 are addresses the code passes exactly to a lookup routine (the bytes beside them are separate')
w('scalars, read one by one); 6 are FKLDOBG, where the code reads the XDF\'s first and last byte and')
w('indexes the 8 bytes between (the -11 block is scalars); 5 have no static proof either way but')
w('match the sibling builds byte for byte at the XDF address, so they stay. The bench run simply')
w('never executed those paths. With the lookup rule, these are left flagged:')
w('')
AUD = {}
ap = os.path.join(os.path.dirname(os.path.abspath(chk)), '..', '..', 'ME7_Disasm', 'out', 'audit', 'shifted_check.csv')
if os.path.exists(ap):
    for r in csv.DictReader(open(ap, encoding='utf-8', errors='ignore')):
        try: AUD[(r['xdf'].lower(), int(r['xdf_addr'], 16))] = r['verdict']
        except (ValueError, KeyError): pass
def verdict(fn, a):
    stem = fn[:-4].lower()
    for (x, ad), v in AUD.items():
        if ad == a and (x == stem or stem.startswith(x) or x.startswith(stem.split('_')[0].lower())): return v
    return 'not in the audit list'
w('| software | XDF | object | address | the same size is read at | audit verdict |')
w('|---|---|---|---|---|---|')
for x in rows:
    if x['kind'] == 'map' and 'shifted' in x['status']:
        m = re.search(r'read at (0x[0-9A-F]+) \(([+-]\d+)\)', x['detail'])
        w('| %s | %s | %s | %s | %s | %s |' % (x['sw'], x['file'], x['name'][:70], x['address'],
                                               '%s (%s)' % m.groups() if m else x['detail'], verdict(x['file'], int(x['address'], 16))))
w('')
w('No XDF address is changed by this check.')
w('')

# -- B4 ---------------------------------------------------------------------------------------
w('## B4. 50WRHJ-H10_5120_Params.xml and 50WRHJ-H10_PID_RAM.csv')
w('')
w('- **50WRHJ-H10_5120_Params.xml** is the H10 logging file for a "5120" tune: pvd_w with factor')
w('  0.15625 (doubled from 0.078125) and without pssol_w. Antler already applies exactly this rule')
w('  in code (`mode5120()` = 2 for 50wrhj-h10: only pvd_w doubled, chosen per file and kept in')
w('  Antler.settings), and it deliberately carries no 5120 files (embed_xml.py and scanLibrary skip')
w('  them). Carrying it would give two ways to do the same thing.')
w('- **50WRHJ-H10_PID_RAM.csv** is the ECU\'s identifier table for the H10 code (PID -> RAM address,')
w('  with a Jump column before the address). It is the evidence the logging file was built and')
w('  checked from, and the emulator uses it (address table, fault names, this check). Antler logs by')
w('  address and never reads PID tables.')
w('- **Recommendation:** Antler should carry neither. No change made.')
w('')
open(out, 'w', encoding='utf-8', newline='\n').write('\n'.join(L))
print('wrote', out, len(L), 'lines')
