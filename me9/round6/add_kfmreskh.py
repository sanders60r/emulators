"""Add the KFMRESKH 6x4 map (Focus RS layout: x 6 x s8 X*10 rpm, y 4 x u8 X*0.75-48 degC, z 4x6 u8 column-major
X*0.0976470588 %) to the six ME9 XDFs where only the MRESKH scalar carried the name. Addresses from round6 G
(matched Focus RS code forms each part); count bytes 6/4 precede the axes; axes equal the Focus RS
breakpoints (y all, x 5 of 6) and the S17576 instance. Template: S17576 uid 0x8014D.  (17 Dec 2026)"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xdfcheck as X
NEW = {'ME9_V50_S04318.xdf': (0x1D3AA5, 0x1C7095, 0x1D38D2), 'ME9_P1_1X25T05_P010C900.xdf': (0x1D56ED, 0x1C8B47, 0x1D551A),
       'ME9_P1_25T_S11857.xdf': (0x1D56FB, 0x1C8B2B, 0x1D5528), 'ME9_P1_25T_S13190.xdf': (0x1D4F55, 0x1C8D1D, 0x1D4D82),
       'ME9_P1_1X25T06_P010D600.xdf': (0x1D4F87, 0x1C8D25, 0x1D4DB4), 'ME9_C30_1X25T07_P010E500.xdf': (0x1D5337, 0x1C8E35, 0x1D5164)}
src = open(os.path.join(X.XDFDIR, 'ME9_P1_25T_S17576.xdf'), encoding='latin-1', newline='').read()
tpl = re.search(r'<XDFTABLE uniqueid="0x8014D".*?</XDFTABLE>', src, re.S).group(0).replace('\r\n', '\n')
for xdf, (ax, ay, az) in NEW.items():
    p = os.path.join(X.XDFDIR, xdf); x = open(p, encoding='latin-1', newline='').read(); nl = '\r\n' if '\r\n' in x else '\n'
    assert not re.search(r'<XDFTABLE[^>]*>\s*<title>KFMRESKH', x), xdf
    uid = max(int(u, 16) for u in re.findall(r'uniqueid="(0x[0-9A-Fa-f]+)"', x)) + 1
    b = tpl.replace('uniqueid="0x8014D"', 'uniqueid="0x%X"' % uid)
    b = b.replace('mmedaddress="0x1D52A7"', 'mmedaddress="0x%X"' % ax).replace('mmedaddress="0x1C8E27"', 'mmedaddress="0x%X"' % ay).replace('mmedaddress="0x1D50D4"', 'mmedaddress="0x%X"' % az)
    b = re.sub(r'<description>.*?</description>', '<description>[17 Dec 2026] Added: the 6x4 map KFMRESKH as the Focus RS code reads it (round6 G: matched Focus code forms x, y and z here; count bytes 6/4 before the axes; y breakpoints equal the Focus RS, x 5 of 6; layout and conversions from the Focus RS A2L/XDF). The object this XDF had under the name KFMRESKH is the MRESKH scalar (flagged). [BOSCH A2L] Torque reserve during catalyst heating. Bosch function LLRMR - 12.170. MAP 4x6, layout GkfWUb, UBYTE, stored column-major.</description>', b, flags=re.S)
    i = x.rindex('</XDFFORMAT>'); x = x[:i] + '  ' + b.replace('\n', nl) + nl + x[i:]
    open(p, 'w', encoding='latin-1', newline='').write(x)
    o = {n: info for n, t, k, info in X.xdf_objects(p) if n == 'KFMRESKH' and 'x' in info}
    print(xdf, hex(uid), {k: hex(v['addr']) for k, v in o['KFMRESKH'].items()})
