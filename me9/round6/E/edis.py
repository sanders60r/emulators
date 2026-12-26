"""dis.py PROG START_HEX COUNT : disassemble an ME9 program image (read-only)."""
import sys, os, capstone
sys.path.insert(0, r'D:\Foundation\emulators\me9')
import enginerun
P = dict(enginerun.programs())
P['FOCUS'] = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\_Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin'
P['V70'] = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S27438 - 3X25T00\0261209108_xRom v70.bin'
def img(p): return open(P.get(p, p), 'rb').read()
if __name__ == '__main__':
    f = img(sys.argv[1])
    md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
    a, n = int(sys.argv[2], 16), int(sys.argv[3])
    for i in md.disasm(f[a:a + 4 * n], a):
        print('%06X  %s  %-8s %s' % (i.address, f[i.address:i.address+4].hex(), i.mnemonic, i.op_str))
