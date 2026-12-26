"""XDF objects per uniqueid (xdfcheck.xdf_objects keys by name, so a name defined twice collapses)."""
import re
def objects(path):
    x = open(path, encoding='latin-1').read(); out = []
    for kind in ('XDFTABLE', 'XDFCONSTANT'):
        for m in re.finditer(r'<%s\b([^>]*)>.*?</%s>' % (kind, kind), x, re.S):
            b = m.group(0); u = re.search(r'uniqueid="([^"]*)"', m.group(1))
            title = re.search(r'<title>(.*?)</title>', b, re.S).group(1).strip()
            parts = {'z': b} if kind == 'XDFCONSTANT' else {am.group(1): am.group(2) for am in re.finditer(r'<XDFAXIS id="(\w)"(.*?)</XDFAXIS>', b, re.S)}
            info = {}
            for k, ab in parts.items():
                e = re.search(r'<EMBEDDEDDATA([^>]*)/>', ab)
                if not e: continue
                at = dict(re.findall(r'(\w+)="([^"]*)"', e.group(1)))
                if 'mmedaddress' in at:
                    info[k] = dict(addr=int(at['mmedaddress'], 16), bits=int(at.get('mmedelementsizebits', '8')),
                                   rows=at.get('mmedrowcount'), cols=at.get('mmedcolcount'))
            out.append(dict(uid=u.group(1) if u else '', title=title, name=title.split(' - ')[0].strip(), kind=kind, parts=info))
    return out
