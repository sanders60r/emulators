"""Dump XDFTABLE blocks of given names from all ME9 XDFs (read-only)."""
import re, sys, glob, os
D = r'D:\Foundation\Sanders_Auto_XDF_Picker\XDF_definitions'
names = sys.argv[1].split(',')
files = sys.argv[2:] or sorted(glob.glob(os.path.join(D, 'ME9_*.xdf')))
for f in files:
    x = open(f if os.path.isabs(f) else os.path.join(D, f), encoding='latin-1').read()
    for m in re.finditer(r'<XDFTABLE\b.*?</XDFTABLE>', x, re.S):
        b = m.group(0)
        t = re.search(r'<title>(.*?)</title>', b, re.S).group(1)
        if t.split(' - ')[0].strip() in names:
            print('=====', os.path.basename(f), 'line', x[:m.start()].count('\n') + 1)
            print(b)
