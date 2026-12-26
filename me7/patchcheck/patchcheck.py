"""Patch checker: run a patcher on a stock bin, boot both in the emulator with the same
stimulus, and report (1) resets, (2) whether every patched hook on a live code path
still reaches its new code, (3) which logged channels differ from stock."""
import sys, os, subprocess, json, glob, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('ME7_SPI', '3')   # 3 states/insn: removes the timing-only resets (README "Timing")
import numpy as np, fastemu, behave, catalog
from match_test_common import xml_channels
from paths import FOUNDATION as FOUND
RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'run_patcher.js')
PATCHERS = {
    'SD': 'Speed Density/SD_Patcher_AutoDetect.html',
    'LA': 'Launch Control & Anti-Lag/LaunchAntiLag_Patcher.html',
    'MS': 'Map Switching/MapSwitch_MULTI.html',
    # FlexFuel_Patcher.html (sensor flex) is retired; the page now is sensorless flex v7.4
    'FF': 'Flex Fuel/Sensorless Flex v7 (50WRHJ GPHJ GSHJ QKHJ QHHJ)/SensorlessFlex_Patcher.html',
    'O2': 'Rear O2 Delete/RearO2_Delete_Patcher.html',
}

def patch(kind, src, dst, extra=None):
    import shutil
    if not shutil.which('node'):
        # no node on this PC: the same driver in headless Chrome (run_patcher_chrome.py)
        import run_patcher_chrome
        ok, msg = run_patcher_chrome.run(os.path.join(FOUND, PATCHERS[kind]), src, dst, extra)
        return ok, msg[:300]
    args = ['node', RUNNER, os.path.join(FOUND, PATCHERS[kind]), src, dst] + ([extra] if extra else [])
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[:300]

def patched(kind, sw):
    """Run the patcher on the catalog's stock bin for sw and return the patched bytes."""
    dst = os.path.join(tempfile.gettempdir(), 'pc_%s_%s.bin' % (sw, kind))
    ok, msg = patch(kind, catalog.B(sw), dst)
    if not ok: raise RuntimeError('%s refused %s: %s' % (kind, sw, msg))
    return open(dst, 'rb').read()

def regions(a, b, gap=4):
    d = np.nonzero(np.frombuffer(a, np.uint8) != np.frombuffer(b, np.uint8))[0]
    out = []
    for i in d:
        if out and i - out[-1][1] <= gap: out[-1][1] = i + 1
        else: out.append([int(i), int(i) + 1])
    return out

def run(flash):
    orig = fastemu.make
    def mk(f, *a, **k):
        e = orig(f, *a, **k); e.profile(True); return e
    fastemu.make = mk
    try:
        snaps, e = behave.record(flash)
    finally:
        fastemu.make = orig
    return snaps, e

def check(sw, kind, extra=None, tag=''):
    src = catalog.B(sw); a = open(src, 'rb').read()
    dst = os.path.join(tempfile.gettempdir(), 'pc_%s_%s%s.bin' % (sw, kind, tag))
    ok, msg = patch(kind, src, dst, extra)
    if not ok: return {'sw': sw, 'patch': kind, 'status': 'REFUSED', 'msg': msg}
    b = open(dst, 'rb').read()
    regs = regions(a, b)
    sa, ea = run(a); sb, eb = run(b)
    ra, rb = ea.srst_reasons(), eb.srst_reasons()
    # hooks: small changed regions whose new bytes jump/call into a changed region (cave)
    big = [(lo, hi) for lo, hi in regs if hi - lo > 12]
    def target(blk, base):
        for k in range(len(blk) - 3):
            if blk[k] in (0xDA, 0xFA):            # CALLS / JMPS seg:addr
                t = (blk[k + 1] << 16) | blk[k + 2] | (blk[k + 3] << 8)
                if any(lo <= t < hi for lo, hi in big): return t
            if blk[k] == 0xD7 and k + 7 < len(blk) and blk[k + 4] == 0xFA:   # EXTP + JMPS
                t = (blk[k + 5] << 16) | blk[k + 6] | (blk[k + 7] << 8)
                if any(lo <= t < hi for lo, hi in big): return t
        return None
    hooks, edits = [], 0
    for lo, hi in regs:
        if hi - lo > 12: continue
        lo2 = max(0, lo - 3); t = target(b[lo2:hi + 3], lo2)
        if t is None: edits += 1; continue
        st = sum(ea.hits(lo - 2, hi).values()); pt = sum(eb.hits(lo - 2, hi).values()); ct = sum(eb.hits(t, t + 2).values())
        hooks.append((hex(lo), hex(t), st, pt, ct))
    caves = [(hex(lo), hi - lo, sum(eb.hits(lo, hi).values())) for lo, hi in regs if hi - lo > 12]
    code_run = sum(1 for c in caves if c[2])
    # channels
    diffs = {}
    xml = catalog.X(sw) + '_Params.xml'
    if os.path.exists(xml):
        for name, addr, word in xml_channels(xml):
            i = behave.addr_to_idx(addr)
            if i is None: continue
            if word:
                va = sa[:, i].astype(int) | (sa[:, i + 1].astype(int) << 8); vb = sb[:, i].astype(int) | (sb[:, i + 1].astype(int) << 8)
            else:
                va, vb = sa[:, i].astype(int), sb[:, i].astype(int)
            d = np.abs(va - vb)
            if d.any(): diffs[name] = [int((d > 0).sum()), int(d.max()), int(max(1, np.abs(va).max()))]
    rpm_ok = True
    return {'sw': sw, 'patch': kind + tag, 'status': 'OK', 'bytes': int(sum(h - l for l, h in regs)), 'regions': len(regs),
            'resets_stock': len(ra), 'resets_patched': len(rb), 'reset_reasons': [r[1] for r in rb][:6],
            'hooks': len(hooks), 'hooks_live_stock': sum(1 for h in hooks if h[2]), 'hooks_dead': [h for h in hooks if h[2] and not h[4]], 'hooks_never_reached': [h[0] for h in hooks if not h[2] and not h[4]], 'inplace_edits': edits, 'caves': len(caves), 'caves_run': code_run,
            'channels_differ': diffs, 'msg': msg}

if __name__ == '__main__':
    kinds = sys.argv[1].split(',') if len(sys.argv) > 1 else list(PATCHERS)
    sws = sys.argv[2].split(',') if len(sys.argv) > 2 else sorted(catalog.BINS)
    out = sys.argv[3] if len(sys.argv) > 3 else 'patchcheck.jsonl'
    with open(out, 'a') as fo:
        for k in kinds:
            for sw in sws:
                try: r = check(sw, k)
                except Exception as ex: r = {'sw': sw, 'patch': k, 'status': 'ERROR', 'msg': repr(ex)[:300]}
                fo.write(json.dumps(r) + '\n'); fo.flush()
                print(json.dumps({x: r.get(x) for x in ('sw', 'patch', 'status', 'bytes', 'resets_stock', 'resets_patched', 'hooks', 'hooks_live_stock', 'hooks_dead', 'caves', 'caves_run')}), ([k for k, v in r.get('channels_differ', {}).items() if v[1] > 0.01 * v[2]][:8] if r['status'] == 'OK' else r['msg'][:150]), flush=True)
