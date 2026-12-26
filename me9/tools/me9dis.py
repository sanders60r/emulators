"""Disassemble a range: me9dis.py START_HEX COUNT"""
import sys, os, capstone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import BIN as B
f = open(B, 'rb').read()
md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
a, n = int(sys.argv[1], 16), int(sys.argv[2])
for i in md.disasm(f[a:a + 4 * n], a):
    print('%06X  %s  %-8s %s' % (i.address, f[i.address:i.address+4].hex(), i.mnemonic, i.op_str))
