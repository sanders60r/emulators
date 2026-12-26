"""Round 6 F: XDF objects with their uniqueid (xdfcheck.xdf_objects keys by name and so hides
same-name duplicates).   python objs.py   -> lists same-name duplicates of named objects in the
ME9 Volvo XDFs (unk_* skipped)."""
import os, re, sys, glob, collections
ME9 = r'D:\Foundation\emulators\me9'
sys.path.insert(0, ME9)
import xdfcheck as X


def objects(path):
    """[(uniqueid, name, title, kind, info, description)] ; info as xdfcheck.xdf_objects."""
    x = open(path, encoding='latin-1').read()
    out = []
    for kind in ('XDFTABLE', 'XDFCONSTANT'):
        for m in re.finditer(r'<%s\b([^>]*)>.*?</%s>' % (kind, kind), x, re.S):
            b = m.group(0)
            uid = re.search(r'uniqueid="([^"]*)"', m.group(1)).group(1)
            title = re.search(r'<title>(.*?)</title>', b, re.S).group(1).strip()
            desc = re.search(r'<description>(.*?)</description>', b, re.S)
            name = title.split(' - ')[0].strip()
            parts = {'z': b} if kind == 'XDFCONSTANT' else {am.group(1): am.group(2) for am in re.finditer(r'<XDFAXIS id="(\w)"(.*?)</XDFAXIS>', b, re.S)}
            info = {}
            for k, ab in parts.items():
                e = re.search(r'<EMBEDDEDDATA([^>]*)/>', ab)
                if not e: continue
                at = dict(re.findall(r'(\w+)="([^"]*)"', e.group(1)))
                if 'mmedaddress' not in at: continue
                eq = re.search(r'<MATH equation="([^"]*)"', ab)
                cnt = int(at.get('mmedrowcount', '1') or 1) * int(at.get('mmedcolcount', '1') or 1)
                ic = re.search(r'<indexcount>(\d+)</indexcount>', ab)
                if k != 'z' and ic: cnt = int(ic.group(1))
                tf = int(at.get('mmedtypeflags', '0'), 16)
                info[k] = dict(addr=int(at['mmedaddress'], 16), bits=int(at.get('mmedelementsizebits', '8')), n=cnt,
                               lsb=bool(tf & 2), signed=bool(tf & 1), eq=eq.group(1) if eq else 'X')
            out.append((uid, name, title, kind, info, desc.group(1) if desc else ''))
    return out


def dups(path):
    by = collections.defaultdict(list)
    for o in objects(path):
        if o[1].lower().startswith('unk_') or not o[1]: continue
        by[o[1]].append(o)
    return {k: v for k, v in by.items() if len(v) > 1}


def fmt(info):
    return ' '.join('%s=0x%X/%d%s%s/%s' % (k, v['addr'], v['bits'], 's' if v['signed'] else 'u', 'L' if v['lsb'] else '', v['eq']) for k, v in sorted(info.items()))


if __name__ == '__main__':
    for p in sorted(glob.glob(os.path.join(X.XDFDIR, 'ME9_*.xdf'))):
        if 'FORD' in p: continue
        for n, v in dups(p).items():
            for uid, name, title, kind, info, d in v:
                print(os.path.basename(p), uid, kind, repr(title[:70]), fmt(info), '|', d[:200].replace('\n', ' '))
