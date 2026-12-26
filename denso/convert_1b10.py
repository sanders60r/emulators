"""Make a plain 1 MB SH7058 image of the 1B10 (V_E6T30_50_1B10) from its WinOLS export.

    python denso/convert_1b10.py [OUT]      default denso/images/1B10_plain.bin (git-ignored)

The export (1.5 MB, "OLS 5.0 17D000") holds flash 0x4000-0xFFFFF at file offset 0, then
0x81000 bytes the ECU's flash does not have (left out). Its first 16 KB equal the 1E10's
0x4000-0x7FFF byte for byte (the same boot), so the missing 0x0000-0x3FFF is taken from the
1E10 read. The export's identifier fields (software name, part numbers) are blank: the
converted ECU answers F194 with "V_E6T30@@_@50_1B10" and no part numbers.
Read-only on the archive.
"""
import os, sys
A = r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso'
EXPORT = A + '/V_E6T30_50_1B10/Volvo S80 3.0 Turbo Benzyna Denso DENSO_GAS V_E6T300_1B10 OLS 5.0 17D000.bin'
BOOT = A + '/V_E6T30_50_1E10/SI6T_1E10_034_10w48_EU_AUT/backup.bin'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'images', '1B10_plain.bin')


def build():
    x = open(EXPORT, 'rb').read(); b = open(BOOT, 'rb').read()
    assert len(x) == 0x17D000 and len(b) == 0x100000
    assert x[:0x4000] == b[0x4000:0x8000], 'the export does not start at 0x4000 of the 1E10 boot'
    img = b[:0x4000] + x[:0xFC000]
    assert img[0x8003:0x8016] == b'ZV_E6T30@@_@50_1B10'
    return img


if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, 'wb').write(build())
    print(out)
