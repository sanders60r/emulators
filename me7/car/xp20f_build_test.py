"""xp20f_build_test.py: the 20FWHJ XP builder (Extended Pressure (XP)\\xp_me70_build.py) on files, no emulation.
   python car/xp20f_build_test.py
 - every sensor choice: stock -> XP -> remove gives the stock bin back byte for byte; only the sites, the cave and the
   pair change; the XP cave stays inside 0xF3000..0xF33FF and nothing else in 0xF0000.. moves
 - speed density, either order: SD then XP == XP then SD then XP (every SD preset x every XP sensor)
 - XP + SD, XP removed: = SD alone on the stock bin (SD's own cave back)
 - refusals: not 20FWHJ, DSUGRAD 5120 file, XP twice, a damaged site, a used cave"""
import os, sys, struct, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
import me70
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod); return mod
XPB = _load('xpb', r'D:\Foundation\Extended Pressure (XP)\xp_me70_build.py')
SDB = _load('sdb', r'D:\Foundation\Speed Density\source\sd_me70_build.py')
q = lambda *a: None
fails = []
def check(cond, what):
    print(('ok    ' if cond else 'FAIL  ') + what); cond or fails.append(what)
def refused(fn, what):
    try: fn(); check(False, 'refuses ' + what)
    except (XPB.XPError, SystemExit, Exception) as e: check(True, 'refuses %s (%s)' % (what, str(e)[:90]))

st = me70.t5()
allowed = set()
for a, o, n, w in XPB.SITES: allowed |= set(range(a, a + len(o)))
allowed |= set(range(XPB.CAVE, XPB.CAVE_END)) | set(range(XPB.PVDK, XPB.PVDK + 4))
sensors = [('stock', {}), ('3bar', {}), ('4bar', {}), ('custom', dict(m_=1000.0, c_=0.0)), ('custom', dict(G=60000, O=-2000))]
for s, kw in sensors:
    x = XPB.build(st, s, log=q, **kw)
    diff = {i for i in range(len(st)) if st[i] != x[i]}
    check(diff <= allowed, 'XP %s %s: %d bytes changed, all at sites / cave / pair' % (s, kw, len(diff)))
    check(XPB.state(x) == 'xp', 'XP %s: state xp' % s)
    check(XPB.remove(x, log=q) == st, 'XP %s -> remove = stock bin' % s)
    g, o = struct.unpack_from('<Hh', x, XPB.PVDK)
    exp = dict(stock=struct.unpack_from('<Hh', st, XPB.PVDK), **XPB.PRESETS).get(s) or ((64000, 0) if 'm_' in kw else (kw.get('G'), kw.get('O')))
    check((g, o) == tuple(exp), 'XP %s: pair %d / %d' % (s, g, o))
# sensor change on an XP bin, and remove still restores the bin's own pair
x = XPB.build(XPB.build(st, '4bar', log=q), '3bar', log=q)
check(struct.unpack_from('<Hh', x, XPB.PVDK) == XPB.PRESETS['3bar'] and XPB.remove(x, log=q) == st, 'XP 4bar then 3bar: pair 3bar; remove = stock bin')
# speed density, either order
# SD's 'stock' sensor takes the boost pair in the bin, which XP may have changed: give it the stock pair explicitly
SDP = dict(stock=dict(G=34624, O=-420), **{k: {} for k in ('3bar', '4bar')})
for sp in ('stock', '3bar', '4bar'):
    sdname = 'custom' if sp == 'stock' else sp
    sd = SDB.build(st, sdname, log=q, **SDP[sp])
    for s, kw in sensors[:3]:
        a = XPB.build(sd, s, log=q, **kw)
        x = XPB.build(st, s, log=q, **kw)
        try: b0 = SDB.build(x, sdname, log=q, **SDP[sp])
        except BaseException as e: b0 = None; print('   SD on XP refused:', e)
        b = XPB.build(b0, 'stock' if s == 'stock' else s, log=q, **kw) if b0 else None
        if b is not None and s != 'stock': pass
        check(b0 is not None and a == b, 'SD %s + XP %s: SD then XP == XP then SD then XP' % (sp, s))
        check(XPB.sd_state(a)[0] == 'xp', 'SD %s + XP %s: SD cave in its XP form' % (sp, s))
        check(XPB.remove(a, log=q) == sd, 'SD %s + XP %s, XP removed = SD alone' % (sp, s))
        try: check(SDB.remove(XPB.remove(a, log=q), log=q) == st, 'SD %s + XP %s: remove XP then SD = stock bin' % (sp, s))
        except BaseException as e: check(False, 'SD remove after XP remove: %s' % e)
# refusals
refused(lambda: XPB.build(st[:-1], log=q), 'a short file')
b = bytearray(st); b[XPB.IDENT_OFF] ^= 1; refused(lambda: XPB.build(bytes(b), log=q), 'another software')
b = bytearray(st); struct.pack_into('<H', b, XPB.DSUGRAD, 8109); refused(lambda: XPB.build(bytes(b), log=q), 'a 5120 file (DSUGRAD 8109)')
refused(lambda: XPB.build(XPB.build(st, log=q), log=q), 'XP twice with nothing to change')
b = bytearray(st); b[0x0569E2] ^= 0xFF; refused(lambda: XPB.build(bytes(b), log=q), 'a changed site (0x0569E2)')
b = bytearray(st); b[XPB.CAVE + 0x100] = 0; refused(lambda: XPB.build(bytes(b), log=q), 'a used cave')
refused(lambda: XPB.remove(st, log=q), 'remove on a stock bin')
print('FAILURES', len(fails)); sys.exit(1 if fails else 0)
