"""Fast logger for Volvo ME7 50GPHJ: a 1 ms CAN stream from the ECU, as a flash patch.

Stock D2 logging (AA/A6) is paced by the Volcano CAN scheduler: one answer frame per 10 ms tick.
This patch adds its own sender on the 1 kHz CC27 interrupt (trap 0x3B, vector 0x80EC, stock
JMPS 00:AEEC). Each tick it samples a list of RAM addresses into a buffer (one whole record at a
time, so a record is consistent) and puts up to BUDGET frames into free CAN1 message objects
11-14 (object 15 is receive-only on the C167). Then it jumps on to the stock handler.

Tester protocol: (1) write the magic word = 0 (stop; the lease does not count while stopped),
(2) write the config bytes +2 onward, (3) write the magic word. Renew the lease (+10) while logging.
To stop: magic = 0. Never re-configure a running logger: its old lease keeps counting during the
upload and can run out before the new magic word lands.

Nothing runs until the tester writes the config block with D2 0xBA (RAM >= 0x303EFE is writable
without security access). Clearing the magic word stops it and frees the objects. RAM is cleared
at every key cycle, so a car with the patch behaves stock until a logger switches it on.

RAM (segment 0x30)
  CFG 0x307400  +0 magic word 0x4C46 ('FL', written last)
                +2 budget: frames per 1 ms tick (1..4)
                +3 frames per record (ceil(record bytes / 7))
                +4 arbitration bytes for the objects: UAR0 UAR1 LAR0 LAR1 (29-bit id, see arb())
                +8 item count (1..48)
                +9 send every n-th tick (0 = automatic: 2 on a 250 kbit/s bus, else 1)
                +10 lease word: ms left; counts down each tick, at 0 the logger stops itself.
                    The tester renews it (one 2-byte D2 0xBA) well before it runs out.
                +0x10 items, 4 bytes each: offset lo, offset hi, segment, size (bytes)
  ST  0x307600  +0 init word (= magic while the objects are set up), +2 frame index,
                +4 record counter, +6 frames sent, +8 records sampled,
                +10 mask of claimed objects (bit 0 = object 13), +12 UAR word claimed with,
                +14 tick counter: +1 every 1 ms while running (log it as an item for exact record times)
                +16 tick divider count
  BUF 0x307700  the sampled record (max 252 bytes = 36 frames)

Frame: byte 0 = frame index (bits 0-5) | record counter (bits 6-7), bytes 1-7 = record bytes.
"""
import struct

# ---- tiny C166 assembler (only the forms used here)
RW = {f'R{i}': i for i in range(16)}
RB = {f'RL{i}': 2 * i for i in range(8)} | {f'RH{i}': 2 * i + 1 for i in range(8)}
CC = {'UC': 0, 'Z': 2, 'NZ': 3, 'C': 8, 'ULT': 8, 'NC': 9, 'UGE': 9, 'UGT': 0xE, 'ULE': 0xF}


class Asm:
    def __init__(self, base):
        self.base, self.code, self.labels, self.fix = base, bytearray(), {}, []

    def here(self):
        return self.base + len(self.code)

    def label(self, n):
        self.labels[n] = self.here()

    def b(self, *x):
        self.code += bytes(x)

    def w(self, v):
        self.code += struct.pack('<H', v & 0xFFFF)

    # data moves
    def mov_ri(self, r, v): self.b(0xE6, 0xF0 | RW[r]); self.w(v)            # MOV Rw, #imm16
    def movb_ri(self, r, v): self.b(0xE7, 0xF0 | RB[r], v & 0xFF, 0)         # MOVB Rb, #imm8
    def mov_rm(self, r, m): self.b(0xF2, 0xF0 | RW[r]); self.w(m)            # MOV Rw, mem
    def movb_rm(self, r, m): self.b(0xF3, 0xF0 | RB[r]); self.w(m)           # MOVB Rb, mem
    def mov_rr(self, d, s): self.b(0xF0, RW[d] << 4 | RW[s])                  # MOV Rw, Rw
    def movbz(self, d, s): self.b(0xC0, RB[s] << 4 | RW[d])                   # MOVBZ Rw, Rb
    def movb_ind_st(self, p, s): self.b(0xB9, RB[s] << 4 | RW[p])             # MOVB [Rw], Rb
    def movb_ld_inc(self, d, p): self.b(0x99, RB[d] << 4 | RW[p])             # MOVB Rb, [Rw+]
    def movb_ld_off(self, d, p, o): self.b(0xF4, RB[d] << 4 | RW[p]); self.w(o)   # MOVB Rb, [Rw+#d16]
    def mov_ld_inc(self, d, p): self.b(0x98, RW[d] << 4 | RW[p])              # MOV Rw, [Rw+]
    def mov_st_off(self, p, o, s): self.b(0xC4, RW[s] << 4 | RW[p]); self.w(o)    # MOV [Rw+#d16], Rw
    def mov_st(self, p, s): self.b(0xB8, RW[s] << 4 | RW[p])                  # MOV [Rw], Rw
    # arithmetic
    def add_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x08, RW[r] << 4 | v)   # ADD Rw, #data3
    def sub_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x28, RW[r] << 4 | v)   # SUB Rw, #data3
    def cmp_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x48, RW[r] << 4 | v)   # CMP Rw, #data3
    def add_ri(self, r, v): self.b(0x06, 0xF0 | RW[r]); self.w(v)             # ADD Rw, #imm16
    def cmp_ri(self, r, v): self.b(0x46, 0xF0 | RW[r]); self.w(v)             # CMP Rw, #imm16
    def add_rr(self, d, s): self.b(0x00, RW[d] << 4 | RW[s])                  # ADD Rw, Rw
    def cmp_rr(self, d, s): self.b(0x40, RW[d] << 4 | RW[s])                  # CMP Rw, Rw
    def cmpb_ri(self, r, v): self.b(0x47, 0xF0 | RB[r], v & 0xFF, 0)         # CMPB Rb, #imm8
    # extension prefixes
    def exts_i(self, seg, n): self.b(0xD7, (n - 1) << 4, seg & 0xFF, 0)       # EXTS #seg, #n
    def exts_r(self, r, n): self.b(0xDC, (n - 1) << 4 | RW[r])                # EXTS Rw, #n
    # flow
    def jmpr(self, cc, lab):
        self.fix.append((len(self.code), lab)); self.b(CC[cc] << 4 | 0x0D, 0)

    def jmps(self, seg, off): self.b(0xFA, seg & 0xFF); self.w(off)          # JMPS seg, off
    def calls(self, seg, off): self.b(0xDA, seg & 0xFF); self.w(off)         # CALLS seg, off
    def rets(self): self.b(0xDB, 0x00)

    def done(self):
        for at, lab in self.fix:
            rel = (self.labels[lab] - (self.base + at + 2)) // 2
            assert -128 <= rel <= 127, lab
            self.code[at + 1] = rel & 0xFF
        return bytes(self.code)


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


SEG = 0x30
CFG, ST, BUF = 0x7400, 0x7600, 0x7700
MAGIC = 0x4C46
VECTOR = 0x80EC                     # trap 0x3B (CC27): stock JMPS 00:AEEC
STOCK_VEC = bytes.fromhex('fa00ecae')
CODE_AT = 0xFE000                   # 0x44 fill on 50GPHJ (zone 0xE4150-0xFFFF0, far from MapSwitch/SD/launch)
OBJ_FIRST, OBJ_END = 0xEFD0, 0xEFF0  # CAN1 objects 13..14 (11 = D2 request RX, 12 = 0x18DA10F1 RX, 15 receive-only)
MAX_ITEMS, MAX_BUF = 48, 252


class A(Asm2):
    def shl_ri(self, r, n): self.b(0x5C, (n << 4) | RW[r])                     # SHL Rw, #data4
    def sub_rr(self, d, s): self.b(0x20, RW[d] << 4 | RW[s])                   # SUB Rw, Rw
    def movb_st_off(self, p, o, s): self.b(0xE4, RB[s] << 4 | RW[p]); self.w(o)  # MOVB [Rw+#d16], Rb
    def movb_rr(self, d, s): self.b(0xF1, RB[d] << 4 | RB[s])                  # MOVB Rb, Rb
    def or_rr(self, d, s): self.b(0x70, RW[d] << 4 | RW[s])                    # OR Rw, Rw
    def x30(self, n): self.exts_i(SEG, n)
    def and_rr(self, d, s): self.b(0x60, RW[d] << 4 | RW[s])                   # AND Rw, Rw
    def cpl(self, r): self.b(0x91, RW[r] << 4)                                 # CPL Rw
    def mov_ld_off(self, d, p, o): self.b(0xD4, RW[d] << 4 | RW[p]); self.w(o)  # MOV Rw, [Rw+#d16]


def arb(ident):
    """C167 CAN arbitration bytes (UAR0 UAR1 LAR0 LAR1) for a 29-bit id."""
    return bytes([(ident >> 21) & 0xFF, (ident >> 13) & 0xFF, (ident >> 5) & 0xFF, (ident << 3) & 0xF8])


REGS = ['R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9']


def build(at=CODE_AT, stock=(0x00, 0xAEEC)):
    """stock: (segment, offset) of the build's own CC27 handler, jumped to at the end."""
    seg, off = at >> 16, at & 0xFFFF
    a = A(off)
    for r in REGS: a.push(r)
    a.x30(1); a.mov_rm('R1', CFG)
    a.cmp_ri('R1', MAGIC); a.jmpa('NZ', 'off')
    a.x30(1); a.mov_rm('R2', ST)
    a.cmp_ri('R2', MAGIC); a.jmpa('Z', 'run')
    # ---- init: claim each candidate object that the firmware has left invalid (MSGVAL reset)
    a.x30(1); a.mov_rm('R4', CFG + 4)          # UAR0 | UAR1 << 8
    a.x30(1); a.mov_rm('R5', CFG + 6)          # LAR0 | LAR1 << 8
    a.mov_ri('R6', OBJ_FIRST); a.mov_ri('R8', 1); a.mov_ri('R9', 0)
    a.label('ini')
    a.movb_ld_off('RL7', 'R6', 0); a.and_ri('R7', 0xC0)
    a.cmp_ri('R7', 0x80); a.jmpr('Z', 'inx')               # valid: the firmware's, leave it
    a.mov_ri('R7', 0xFF7F); a.mov_st('R6', 'R7')          # MSGVAL reset
    a.mov_st_off('R6', 2, 'R4'); a.mov_st_off('R6', 4, 'R5')
    a.movb_ri('RL7', 0x8C); a.movb_st_off('R6', 6, 'RL7')  # DLC 8, transmit, extended
    a.mov_ri('R7', 0x5595); a.mov_st('R6', 'R7')          # MSGVAL set, rest reset
    a.or_rr('R9', 'R8')
    a.label('inx')
    a.add_rr('R8', 'R8')
    a.add_ri('R6', 16); a.cmp_ri('R6', OBJ_END); a.jmpr('NZ', 'ini')
    a.x30(1); a.mov_mr(ST + 10, 'R9')                      # claimed mask
    a.x30(1); a.mov_mr(ST + 12, 'R4')                      # UAR word we claimed with
    a.mov_ri('R2', 0)
    a.x30(1); a.mov_mr(ST + 2, 'R2')
    a.mov_ri('R2', MAGIC)
    a.x30(1); a.mov_mr(ST, 'R2')
    # ---- run
    a.label('run')
    a.x30(1); a.mov_rm('R1', ST + 14); a.add_ri3('R1', 1)         # 1 ms tick counter (ECU time for the records)
    a.x30(1); a.mov_mr(ST + 14, 'R1')
    a.x30(1); a.mov_rm('R1', CFG + 10)                            # lease (ms left)
    a.cmp_ri3('R1', 0); a.jmpr('NZ', 'lease')
    a.x30(1); a.mov_mr(CFG, 'R1')                                 # expired: clear the magic, stop
    a.jmpa('UC', 'off')
    a.label('lease')
    a.sub_ri3('R1', 1)
    a.x30(1); a.mov_mr(CFG + 10, 'R1')
    # Send-rate divider, CFG+9: 0 = automatic (every 2nd tick on a 250 kbit/s bus, as on the 2003-04
    # builds, so the bus load stays near 27 %; every tick at 500 kbit/s), else every n-th tick.
    a.x30(1); a.movb_rm('RL3', CFG + 9); a.movbz('R3', 'RL3')
    a.cmp_ri3('R3', 0); a.jmpr('NZ', 'divset')
    a.mov_ri('R3', 1)
    a.mov_rm('R4', 0xEF04); a.and_ri('R4', 0x003F)                # CAN1 BTR: baud prescaler
    a.cmp_ri3('R4', 1); a.jmpr('ULE', 'divset')                    # 0 / 1: 500 kbit/s
    a.mov_ri('R3', 2)
    a.label('divset')
    a.cmp_ri3('R3', 1); a.jmpr('ULE', 'divok')
    a.x30(1); a.mov_rm('R4', ST + 16); a.add_ri3('R4', 1)
    a.cmp_rr('R4', 'R3'); a.jmpr('ULT', 'divkeep')
    a.mov_ri('R4', 0)
    a.label('divkeep')
    a.x30(1); a.mov_mr(ST + 16, 'R4')
    a.cmp_ri3('R4', 0); a.jmpa('NZ', 'exit')                      # not this tick
    a.label('divok')
    a.x30(1); a.movb_rm('RL3', CFG + 2); a.movbz('R3', 'RL3')    # budget
    a.x30(1); a.mov_rm('R9', ST + 10)                             # claimed mask
    a.x30(1); a.mov_rm('R5', CFG + 4)                             # our UAR word
    # Frames leave in object order (lowest first). A new frame may only go into an object
    # above every one of ours that is still waiting, so a record's frames never overtake
    # each other on the bus (object 13 busy: 14 can still take one; 14 busy: wait).
    a.mov_ri('R2', OBJ_FIRST); a.mov_ri('R1', 1)                   # first object we may load
    a.mov_ri('R6', OBJ_FIRST); a.mov_ri('R8', 1)
    a.label('chk')
    a.mov_rr('R4', 'R9'); a.and_rr('R4', 'R8'); a.jmpr('Z', 'chkn')
    a.movb_ld_off('RL4', 'R6', 6); a.cmpb_ri('RL4', 0x8C); a.jmpr('NZ', 'chkn')    # not ours any more:
    a.mov_ld_off('R4', 'R6', 2); a.cmp_rr('R4', 'R5'); a.jmpr('NZ', 'chkn')        # the loop below drops it
    a.movb_ld_off('RL4', 'R6', 1); a.and_ri('R4', 0x30)
    a.cmp_ri('R4', 0x20); a.jmpr('NZ', 'chkn')
    a.mov_rr('R2', 'R6'); a.add_ri('R2', 16); a.mov_rr('R1', 'R8'); a.add_rr('R1', 'R1')   # waiting: start above it
    a.label('chkn')
    a.add_rr('R8', 'R8'); a.add_ri('R6', 16); a.cmp_ri('R6', OBJ_END); a.jmpr('NZ', 'chk')
    a.mov_rr('R6', 'R2'); a.mov_rr('R8', 'R1')
    a.label('obj')
    a.cmp_ri3('R3', 0); a.jmpa('Z', 'exit')
    a.cmp_ri('R6', OBJ_END); a.jmpa('Z', 'exit')
    a.mov_rr('R4', 'R9'); a.and_rr('R4', 'R8'); a.jmpa('Z', 'next')   # not ours
    a.movb_ld_off('RL4', 'R6', 0); a.and_ri('R4', 0xC0)
    a.cmp_ri('R4', 0x80); a.jmpr('NZ', 'lost')                # MSGVAL reset (CAN re-init): lost
    a.movb_ld_off('RL4', 'R6', 6); a.cmpb_ri('RL4', 0x8C); a.jmpr('NZ', 'lost')
    a.mov_ld_off('R4', 'R6', 2); a.cmp_rr('R4', 'R5'); a.jmpr('Z', 'mine')
    a.label('lost')                                          # the firmware re-used or reset it: give it up
    a.mov_rr('R4', 'R8'); a.cpl('R4'); a.and_rr('R9', 'R4')
    a.x30(1); a.mov_mr(ST + 10, 'R9')
    a.cmp_ri3('R9', 0); a.jmpa('NZ', 'next')
    a.x30(1); a.mov_mr(ST, 'R9')                             # none left: claim again next tick
    a.jmpa('UC', 'exit')
    a.label('mine')
    a.movb_ld_off('RL4', 'R6', 1); a.and_ri('R4', 0x30)
    a.cmp_ri('R4', 0x20); a.jmpa('Z', 'next')               # TXRQ still set: busy
    a.x30(1); a.mov_rm('R1', ST + 2)                         # frame index
    a.cmp_ri3('R1', 0); a.jmpa('NZ', 'send')
    # ---- sample one record (index 0)
    a.push('R5'); a.push('R8')
    a.x30(1); a.movb_rm('RL1', CFG + 8); a.movbz('R1', 'RL1')
    a.cmp_ri('R1', MAX_ITEMS); a.jmpr('ULE', 'nok')
    a.mov_ri('R1', MAX_ITEMS)
    a.label('nok')
    a.mov_ri('R2', CFG + 0x10); a.mov_ri('R5', BUF)
    a.label('item')
    a.cmp_ri3('R1', 0); a.jmpr('Z', 'sampled')
    a.x30(2); a.mov_ld_inc('R4', 'R2'); a.mov_ld_inc('R7', 'R2')
    a.movbz('R8', 'RH7'); a.movbz('R7', 'RL7')
    a.label('byte')
    a.cmp_ri3('R8', 0); a.jmpr('Z', 'inext')
    a.exts_r('R7', 1); a.movb_ld_inc('RL0', 'R4')
    a.cmp_ri('R5', BUF + MAX_BUF); a.jmpr('UGE', 'full')       # never past the buffer
    a.x30(1); a.movb_ind_st('R5', 'RL0')
    a.add_ri3('R5', 1)
    a.label('full')
    a.sub_ri3('R8', 1); a.jmpr('UC', 'byte')
    a.label('inext')
    a.sub_ri3('R1', 1); a.jmpr('UC', 'item')
    a.label('sampled')
    a.pop('R8'); a.pop('R5')
    a.x30(1); a.mov_rm('R1', ST + 8); a.add_ri3('R1', 1)
    a.x30(1); a.mov_mr(ST + 8, 'R1')
    a.mov_ri('R1', 0)
    # ---- send frame R1 from object R6
    a.label('send')
    a.mov_rr('R2', 'R1'); a.shl_ri('R2', 3); a.sub_rr('R2', 'R1'); a.add_ri('R2', BUF)   # BUF + 7*idx
    a.mov_ri('R7', 0xFAFF); a.mov_st('R6', 'R7')            # CPUUPD + NEWDAT set
    a.x30(1); a.movb_rm('RL7', ST + 4)                       # record counter
    a.shl_ri('R7', 6); a.or_rr('R7', 'R1')
    a.movb_st_off('R6', 7, 'RL7')
    for i in range(7):
        a.x30(1); a.movb_ld_inc('RL7', 'R2')
        a.movb_st_off('R6', 8 + i, 'RL7')
    a.mov_ri('R7', 0xE7FF); a.mov_st('R6', 'R7')            # TXRQ set, CPUUPD reset
    a.x30(1); a.mov_rm('R7', ST + 6); a.add_ri3('R7', 1)
    a.x30(1); a.mov_mr(ST + 6, 'R7')
    a.add_ri3('R1', 1)
    a.x30(1); a.movb_rm('RL7', CFG + 3); a.movbz('R7', 'RL7')
    a.cmp_ri('R7', MAX_BUF // 7); a.jmpr('ULE', 'fok')
    a.mov_ri('R7', MAX_BUF // 7)
    a.label('fok')
    a.cmp_rr('R1', 'R7'); a.jmpr('ULT', 'keep')
    a.mov_ri('R1', 0)
    a.x30(1); a.mov_rm('R7', ST + 4); a.add_ri3('R7', 1)
    a.x30(1); a.mov_mr(ST + 4, 'R7')
    a.label('keep')
    a.x30(1); a.mov_mr(ST + 2, 'R1')
    a.sub_ri3('R3', 1)
    a.label('next')
    a.add_rr('R8', 'R8')
    a.add_ri('R6', 16); a.jmpa('UC', 'obj')
    # ---- stopped: free the objects we still hold, once
    a.label('off')
    a.x30(1); a.mov_rm('R2', ST)
    a.cmp_ri('R2', MAGIC); a.jmpa('NZ', 'exit')
    a.x30(1); a.mov_rm('R9', ST + 10)
    a.x30(1); a.mov_rm('R5', ST + 12)                        # UAR word we claimed with
    a.mov_ri('R6', OBJ_FIRST); a.mov_ri('R8', 1)
    a.label('fr')
    a.mov_rr('R4', 'R9'); a.and_rr('R4', 'R8'); a.jmpr('Z', 'frx')
    a.movb_ld_off('RL4', 'R6', 6); a.cmpb_ri('RL4', 0x8C); a.jmpr('NZ', 'frx')
    a.mov_ld_off('R4', 'R6', 2); a.cmp_rr('R4', 'R5'); a.jmpr('NZ', 'frx')
    a.mov_ri('R7', 0xFF7F); a.mov_st('R6', 'R7')
    a.label('frx')
    a.add_rr('R8', 'R8')
    a.add_ri('R6', 16); a.cmp_ri('R6', OBJ_END); a.jmpr('NZ', 'fr')
    a.mov_ri('R2', 0)
    a.x30(1); a.mov_mr(ST, 'R2')
    a.x30(1); a.mov_mr(ST + 10, 'R2')
    a.label('exit')
    for r in reversed(REGS): a.pop(r)
    a.jmps(stock[0], stock[1])
    return a.done()


def stock_target(flash):
    """The build's CC27 handler from the vector at 0x80EC (a JMPS seg:off), or None."""
    v = flash[VECTOR:VECTOR + 4]
    if v[0] != 0xFA: return None
    return v[1], v[2] | v[3] << 8


def code_build(flash):
    """Volvo code build of the file ('70195G8', '70195H10', ...), from the ident at 0x10000-0x1FFFF."""
    i = flash.find(b'///7019', 0x10000, 0x20000)
    return flash[i + 3:i + 14].split(b'/')[0].decode('ascii', 'replace') if i >= 0 else ''


def patch(flash, at=CODE_AT):
    """Adds the logger. Works on every 50-series build: the hook is the CC27 vector at 0x80EC on all of
    them, the code goes at 0xFE000 (0x44 fill on 2005+ builds, erased 0xFF on the 2003-04 Q builds)."""
    f = bytearray(flash)
    st = stock_target(f)
    if st is None or (st[0] << 16 | st[1]) == at:
        raise ValueError('vector 0x80EC is not a stock JMPS (%s)' % f[VECTOR:VECTOR + 4].hex())
    code = build(at, st)
    fill = f[at]
    if fill not in (0x44, 0xFF) or f[at:at + len(code) + 16] != bytes([fill]) * (len(code) + 16):
        raise ValueError('code zone 0x%X is not free' % at)
    f[at:at + len(code)] = code
    f[VECTOR:VECTOR + 4] = bytes([0xFA, at >> 16]) + struct.pack('<H', at & 0xFFFF)
    return bytes(f), len(code)


def unpatch(flash, stock_vec, fill, at=CODE_AT):
    f = bytearray(flash)
    code = build(at, (stock_vec[1], stock_vec[2] | stock_vec[3] << 8))
    if f[at:at + len(code)] != code: raise ValueError('no fast-log patch here')
    f[at:at + len(code)] = bytes([fill]) * len(code)
    f[VECTOR:VECTOR + 4] = stock_vec
    return bytes(f)


def config(items, ident=0x1FFFFE21, budget=1, lease_ms=3000):
    """Config block bytes for CFG (magic last: write bytes [2:] first, then the magic word)."""
    assert 1 <= len(items) <= MAX_ITEMS and 1 <= budget <= 4
    n = sum(s for _, s in items); assert n <= MAX_BUF
    nfr = (n + 6) // 7
    b = bytearray(0x10 + 4 * len(items))
    struct.pack_into('<HBB', b, 0, MAGIC, budget, nfr); b[4:8] = arb(ident); b[8] = len(items)
    struct.pack_into('<H', b, 10, lease_ms)
    for k, (addr, size) in enumerate(items):
        struct.pack_into('<HBB', b, 0x10 + 4 * k, addr & 0xFFFF, addr >> 16, size)
    return bytes(b), nfr, n


def decode(frames, nfr, n):
    """frames: [(time, data8)] -> [(time, record bytes)] of complete records (same counter, all indexes)."""
    out = []; cur = {}; ctr = None; t0 = None
    for t, d in frames:
        idx, c = d[0] & 0x3F, d[0] >> 6
        if idx == 0: cur = {}; ctr = c; t0 = t
        if c != ctr: continue
        cur[idx] = d[1:8]
        if len(cur) == nfr and idx == nfr - 1:
            out.append((t0, b''.join(cur[i] for i in range(nfr))[:n])); cur = {}
    return out


if __name__ == '__main__':
    code = build()
    print(len(code), 'bytes'); open('/tmp/fastlog_code.bin', 'wb').write(code)
