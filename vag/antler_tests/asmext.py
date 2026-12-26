# Extra C166 instruction forms for the fast-read handler, on top of ramhandler.Asm
import sys
sys.path.insert(0, '/home/claude/fastread')
from ramhandler_orig import Asm, RW, RB, CC
import struct

def bitoff(sfr):
    assert 0xFF00 <= sfr <= 0xFFDE and sfr % 2 == 0
    return 0x80 + (sfr - 0xFF00) // 2

class Asm2(Asm):
    def push(self, r): self.b(0xEC, 0xF0 | RW[r])                          # PUSH Rw
    def pop(self, r): self.b(0xFC, 0xF0 | RW[r])                           # POP Rw
    def bclr(self, sfr, bit): self.b((bit << 4) | 0x0E, bitoff(sfr))       # BCLR sfr.bit
    def bset(self, sfr, bit): self.b((bit << 4) | 0x0F, bitoff(sfr))       # BSET sfr.bit
    def mov_mr(self, m, r): self.b(0xF6, 0xF0 | RW[r]); self.w(m)          # MOV mem, Rw
    def movb_mr(self, m, r): self.b(0xF7, 0xF0 | RB[r]); self.w(m)         # MOVB mem, Rb
    def and_ri(self, r, v): self.b(0x66, 0xF0 | RW[r]); self.w(v)          # AND Rw, #imm16
    def sub_ri(self, r, v): self.b(0x26, 0xF0 | RW[r]); self.w(v)          # SUB Rw, #imm16
    def movb_ind_ld(self, d, p): self.b(0xA9, RB[d] << 4 | RW[p])          # MOVB Rb, [Rw]
    def jb(self, sfr, bit, lab, neg=False):                                 # JB / JNB sfr.bit, rel
        self.fix.append((len(self.code), lab, 'bit'))
        self.b(0x9A if neg else 0x8A, bitoff(sfr), 0, bit << 4)
    def jmpa(self, cc, lab):                                                # JMPA cc, caddr (same segment)
        self.fix.append((len(self.code), lab, 'abs'))
        self.b(0xEA, CC[cc] << 4, 0, 0)
    def done(self):
        for item in self.fix:
            at, lab = item[0], item[1]
            if len(item) == 3 and item[2] == 'bitrel':      # raw JB/JNB: rel byte at `at`, instruction ends at at+2
                rel = (self.labels[lab] - (self.base + at + 2)) // 2
                assert -128 <= rel <= 127, lab
                self.code[at] = rel & 0xFF
                continue
            if len(item) == 3 and item[2] == 'abs':
                struct.pack_into('<H', self.code, at + 2, self.labels[lab] & 0xFFFF)
                continue
            if len(item) == 3:      # bit jump: rel in byte 2, relative to the end of the 4-byte instruction
                rel = (self.labels[lab] - (self.base + at + 4)) // 2
                assert -128 <= rel <= 127, lab
                self.code[at + 2] = rel & 0xFF
            else:
                rel = (self.labels[lab] - (self.base + at + 2)) // 2
                assert -128 <= rel <= 127, lab
                self.code[at + 1] = rel & 0xFF
        return bytes(self.code)
