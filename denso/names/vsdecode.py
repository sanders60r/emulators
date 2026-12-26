import zipfile, io, glob, os, sys
src = 'D:/Foundation/vida/vida_export2/scripts'; out = 'vscripts'; n = 0; bad = 0
for f in sorted(glob.glob(src + '/ScriptContent_*.txt')):
    for line in open(f, encoding='latin1'):
        if '|0x' not in line: continue
        key, hx = line.split('|', 1); key = key.strip(); hx = hx.strip()[2:]
        try:
            z = zipfile.ZipFile(io.BytesIO(bytes.fromhex(hx)))
            for nm in z.namelist():
                open(os.path.join(out, key + '_' + os.path.basename(nm)), 'wb').write(z.read(nm)); n += 1
        except Exception as e: bad += 1
print('files', n, 'bad', bad)
