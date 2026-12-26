"""Sync audit: is every copy the same as its master? (D:\\Foundation\\INDEX.md, "change the master,
then the copy"). Reads only; writes nothing outside a temp folder.

    python tools/sync_audit.py [--root D:\\Foundation] [--out report.txt]

Pairs checked
  1. ME7_Logging_Library\\**            -> Antler\\LoggingLibrary\\**           (byte for byte)
     ME9_Logging_Library\\ME9 P1\\**     -> Antler\\LoggingLibrary\\ME9 P1\\**
     Denso_Logging_Library\\**.xml     -> Antler\\LoggingLibrary\\Denso\\** (every build)
     A master with no copy is listed; 5120 files, LDRPID files and PID / RAM tables are not
     carried by Antler on purpose (build.bat / embed_xml.py leave them out).
  2. Antler\\LoggingLibrary            -> Antler\\Antler\\src\\BuiltinXml.cpp     (embed_xml.py run again
                                                                             into a temp file)
  3. Sanders_Auto_XDF_Picker\\XDF_definitions\\*.xdf -> DEFS in xdf_picker.py and in
     Sanders_Auto_XDF_Picker.html (each entry decoded and compared)
  4. FKKVS_Correction, LDRPID_Precontrol_Generator, KFZW_Knock_Blender pages
                                       -> Antler\\CalibrationTools\\*.html -> Antler\\Antler\\src\\*Defs.inc
     (the defs tools run again into a temp tree)
  5. main.cpp tables: every kXmlFits file is in Antler\\LoggingLibrary; every ME7 logging file
     there has a kXmlFits entry; every kMe9Builds file key has a folder under ME9 P1.
     All-channels files (*_Full_Params.xml) are copied byte for byte like the rest (pair 1) and
     baked in compressed (pair 2); they need no kXmlFits entry (Detect never picks them), but
     each must sit next to its curated <software>_Params.xml.
Exit code 0 when every pair matches, 1 otherwise."""
import os, sys, re, json, gzip, base64, hashlib, shutil, subprocess, tempfile, argparse

ap = argparse.ArgumentParser()
ap.add_argument('--root', default=r'D:\Foundation' if os.name == 'nt' else '/mnt/user-data/uploads/Foundation')
ap.add_argument('--out')
a = ap.parse_args()
R = a.root
out = []; bad = 0
def say(s=''): out.append(s); print(s)
def fail(s):
    global bad; bad += 1; say('  MISMATCH ' + s)
def rd(p): return open(p, 'rb').read()
def files(top):
    for d, _, ns in os.walk(top):
        for n in ns: yield os.path.relpath(os.path.join(d, n), top).replace('\\', '/')

ANT = os.path.join(R, 'Antler'); LIBC = os.path.join(ANT, 'LoggingLibrary'); SRC = os.path.join(ANT, 'Antler', 'src')

# 1. logging files
say('== 1. Logging library -> Antler\\LoggingLibrary')
ME7 = os.path.join(R, 'ME7_Logging_Library'); ME9 = os.path.join(R, 'ME9_Logging_Library', 'ME9 P1')
def master_of(rel):
    if rel.startswith('ME9 P1/'): return os.path.join(ME9, rel[len('ME9 P1/'):])
    return os.path.join(ME7, rel)
n = same = 0
for rel in sorted(files(LIBC)):
    if rel.startswith('Denso/'): continue                     # pair 1b checks these
    n += 1; m = master_of(rel)
    if not os.path.exists(m): fail('%s: no master (%s)' % (rel, m)); continue
    if rd(m) != rd(os.path.join(LIBC, rel)):
        eol = rd(m).replace(b'\r\n', b'\n') == rd(os.path.join(LIBC, rel)).replace(b'\r\n', b'\n')
        fail('%s differs from its master%s' % (rel, ' (line endings only)' if eol else ''))
    else: same += 1
say('  %d copies, %d identical to their master' % (n, same))
nocopy = []; design = 0
for top, pre in ((ME7, ''), (ME9, 'ME9 P1/')):
    for rel in files(top):
        r = pre + rel
        if os.path.exists(os.path.join(LIBC, r)): continue
        low = r.lower()
        if top == ME7 and not (low.startswith('-2004 identifiers/') or low.startswith('2005+ identifiers/') or low == 'readme.txt'):
            continue                                           # tools and notes of the library itself
        if '5120' in low or 'ldrpid' in low or low.endswith('.csv') or not (low.endswith('.xml') or low.endswith('.txt')):
            design += 1; continue
        nocopy.append(r)
say('  masters not carried by design (5120, LDRPID, PID tables, other files): %d' % design)
for r in sorted(nocopy): fail('%s: master with no copy in Antler' % r)

# 1b. Denso logging files: master -> Antler's logging library (XMLs only)
say('\n== 1b. Denso_Logging_Library -> Antler\\LoggingLibrary\\Denso')
DEN = os.path.join(R, 'Denso_Logging_Library'); DENC = os.path.join(ANT, 'LoggingLibrary', 'Denso')
if os.path.isdir(DEN) or os.path.isdir(DENC):
    ms = {r for r in files(DEN) if r.lower().endswith('.xml')} if os.path.isdir(DEN) else set()
    cs = set(files(DENC)) if os.path.isdir(DENC) else set()
    for r in sorted(cs - ms): fail('Denso/%s: no master' % r)
    for r in sorted(ms - cs): fail('Denso/%s: master with no copy in the Antler library' % r)
    same = sum(1 for r in ms & cs if rd(os.path.join(DEN, r)) == rd(os.path.join(DENC, r)))
    for r in sorted(ms & cs):
        if rd(os.path.join(DEN, r)) != rd(os.path.join(DENC, r)): fail('Denso/%s differs from its master' % r)
    say('  %d copies, %d identical to their master' % (len(cs), same))

# 2. BuiltinXml.cpp
say('\n== 2. Antler\\LoggingLibrary -> BuiltinXml.cpp')
tmp = tempfile.mkdtemp(prefix='_syncaudit_', dir=R)    # same drive as the library (embed_xml.py makes a relative include)
try:
    tcpp = os.path.join(tmp, 'BuiltinXml.cpp')
    subprocess.run([sys.executable, os.path.join(ANT, 'tools', 'embed_xml.py'), LIBC, tcpp, 'builtin'],
                   check=True, capture_output=True)
    norm = lambda b: re.sub(rb'#include "[^"]*BuiltinXml.hpp"', b'#include "BuiltinXml.hpp"', b.replace(b'\r\n', b'\n'))
    if norm(rd(tcpp)) == norm(rd(os.path.join(SRC, 'BuiltinXml.cpp'))): say('  BuiltinXml.cpp matches the library')
    else: fail('BuiltinXml.cpp is older than Antler\\LoggingLibrary (run build.bat)')

    # 3. picker
    say('\n== 3. XDF_definitions -> xdf_picker.py and Sanders_Auto_XDF_Picker.html')
    PK = os.path.join(R, 'Sanders_Auto_XDF_Picker'); XD = os.path.join(PK, 'XDF_definitions')
    s = open(os.path.join(PK, 'xdf_picker.py'), encoding='utf-8').read()
    P = json.loads(re.search(r'^DEFS=(\{.*\})$', s, re.M).group(1))
    h = open(os.path.join(PK, 'Sanders_Auto_XDF_Picker.html'), encoding='utf-8').read()
    i = h.index('const DEFS='); j = h.index('const OFFS=')
    H = json.loads(h[i + len('const DEFS='):j].rstrip().rstrip(';'))
    xdfs = {f[:-4]: f for f in os.listdir(XD) if f.lower().endswith('.xdf')}
    ok = 0
    for k, f in sorted(xdfs.items()):
        data = rd(os.path.join(XD, f)); good = True
        if k not in P or gzip.decompress(base64.b64decode(P[k])) != data: fail('%s: xdf_picker.py copy differs or is missing' % f); good = False
        if k not in H or gzip.decompress(base64.b64decode(H[k]['gz'])) != data: fail('%s: html copy differs or is missing' % f); good = False
        ok += good
    for k in sorted(set(P) - set(xdfs)): fail('xdf_picker.py carries %s, which has no master XDF' % k)
    for k in sorted(set(H) - set(xdfs)): fail('the html carries %s, which has no master XDF' % k)
    say('  %d XDFs, %d identical in both the .py and the .html' % (len(xdfs), ok))

    # 4. calibration tools
    say('\n== 4. Calibration tool pages -> CalibrationTools -> *Defs.inc')
    CT = os.path.join(ANT, 'CalibrationTools')
    pages = [('FKKVS_Correction', 'Injector_Base_Correction.html', 'injector_defs.py', ['InjectorDefs.inc']),
             ('FKKVS_Correction', 'FKKVS_Correction.html', 'fkkvs_defs.py', ['FkkvsDefs.inc']),
             ('LDRPID_Precontrol_Generator', 'LDRPID_Boost_Suite.html', 'boost_defs.py', ['BoostDefs.inc']),
             ('KFZW_Knock_Blender', 'KFZW_Knock_Blender.html', 'kfzw_defs.py', ['KnockDefs.inc', 'KnockProgs.inc'])]
    for folder, page, tool, incs in pages:
        m = os.path.join(R, folder, page); c = os.path.join(CT, page)
        if not os.path.exists(m): say('  %s: master folder not here, copy taken as is' % page)
        elif rd(m) != rd(c): fail('%s: CalibrationTools copy differs from %s' % (page, m))
        else: say('  %s: copy identical to its master' % page)
        t = os.path.join(tmp, tool[:-3]); os.makedirs(os.path.join(t, 'tools')); os.makedirs(os.path.join(t, 'Antler', 'src'))
        shutil.copy(os.path.join(ANT, 'tools', tool), os.path.join(t, 'tools', tool))
        r_ = subprocess.run([sys.executable, os.path.join(t, 'tools', tool), c], capture_output=True, cwd=t)
        if r_.returncode: fail('%s failed: %s' % (tool, r_.stderr.decode(errors='ignore')[-200:])); continue
        for inc in incs:
            g = os.path.join(t, 'Antler', 'src', inc)
            if not os.path.exists(g): fail('%s wrote no %s' % (tool, inc)); continue
            if rd(g).replace(b'\r\n', b'\n') != rd(os.path.join(SRC, inc)).replace(b'\r\n', b'\n'):
                fail('%s is older than %s (run build.bat)' % (inc, page))
            else: say('  %s matches %s' % (inc, page))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# 5. main.cpp tables
say('\n== 5. main.cpp tables')
mc = open(os.path.join(SRC, 'main.cpp'), encoding='utf-8', errors='ignore').read()
blk = mc[mc.index('const XmlFit kXmlFits[]'):]; blk = blk[:blk.index('};')]
fits = re.findall(r'\{"([^"]+)",\s*[0-9.]+\}', blk)
for f in fits:
    if not os.path.exists(os.path.join(LIBC, f)): fail('kXmlFits names %s, not in Antler\\LoggingLibrary' % f)
lib_xml = [r for r in files(LIBC) if r.lower().endswith('_params.xml') and not r.startswith('ME9 P1/') and not r.startswith('Denso/')
           and '5120' not in r and 'ldrpid' not in r.lower() and '_full_' not in r.lower()]
for r in sorted(set(lib_xml) - set(fits)): fail('%s has no kXmlFits entry (Detect cannot check its fit)' % r)
say('  kXmlFits: %d entries, %d ME7 logging files' % (len(fits), len(lib_xml)))
full_xml = [r for r in files(LIBC) if '_full_params.xml' in r.lower()]
for r in full_xml:
    cur = r[:-len('_Full_Params.xml')] + '_Params.xml'
    if not os.path.exists(os.path.join(LIBC, cur)): fail('%s has no curated file %s next to it' % (r, cur))
say('  all-channels files: %d, each next to its curated file' % len(full_xml))
# Same rule as Antler's --selftest: no logging file names a channel twice (names compared case-insensitively).
nx = 0
for r in sorted(x for x in files(LIBC) if x.lower().endswith('.xml')):
    nx += 1
    nm = [m.decode('utf-8', 'replace').strip().lower() for m in re.findall(rb'<name>([^<]*)</name>', rd(os.path.join(LIBC, r)))]
    seen = set(); dup = sorted(set(k for k in nm if k in seen or seen.add(k)))
    if dup: fail('%s: channel name(s) in the file twice (case-insensitive): %s' % (r, ', '.join(dup[:10])))
say('  %d logging files checked for channels named twice' % nx)
blk = mc[mc.index('const Me9Build kMe9Builds[]'):]; blk = blk[:blk.index('};')]
for prog, key in re.findall(r'\{"([^"]+)",\s*0x[0-9A-Fa-f]+,\s*"([^"]+)"\}', blk):
    if not os.path.isdir(os.path.join(LIBC, 'ME9 P1', key)): fail('kMe9Builds %s -> %s: no ME9 P1 folder' % (prog, key))
say('  kMe9Builds checked')

say('\n%s' % ('ALL IN SYNC' if not bad else '%d MISMATCHES' % bad))
if a.out: open(a.out, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
sys.exit(1 if bad else 0)
