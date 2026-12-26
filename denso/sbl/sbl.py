"""Clean-room 2 MB Denso restyling SBL (SH72543R / SH-2A), entry 0xFFF88800 -- where the 13A200 PBL
stages and jumps to the secondary bootloader.  This module holds the SBL source and assembles it.

What's here (built + proven in the emulator):
  _start / main_loop : receive a UDS request over RCAN/ISO-15765, dispatch it, send the response
  isotp_recv         : ISO-TP reassembly -- single frame, first frame + flow control + consecutive
  isotp_send_sf      : single-frame TX (every flash response is <= 7 bytes, so one frame suffices)
  isotp_send_fc      : flow-control (30 00 00) after a first frame
  can_rx             : poll RXPR for the physical-request mailbox, copy the frame out, clear RXPR
  uds_dispatch(req,rlen,resp)->rlen : the UDS service layer that drives the flash-core
       31 01 FF00 <addr4><len4>   RoutineControl: erase the EB blocks spanning [addr, addr+len)
       34 00 44 <addr4><len4>     RequestDownload: set download pointer, enter ROM P/E
       36 <seq> <data...>         TransferData: program data in 256-byte units, advancing
       37 [crc]                   RequestTransferExit: leave P/E
       31 01 0304                 RoutineControl: finalize / checkValidApplication
       3E 00                      TesterPresent
       <other>                    7F <sid> 11 (serviceNotSupported)
  flash-core         : FENTRYR enter/exit, 8/64/128 KB block erase, 256-byte FACI program, FRDY wait

Transport reuses the mailboxes the PBL already configured on RCAN channel A (operational at handoff):
  MB0 @0xFFFFD100 receives the physical request 0x7E0; MB2 @0xFFFFD140 transmits the response 0x7E8.
  The SBL does NOT re-init the channel or bit timing -- it just polls RXPR / writes TXPR, so it does
  not disturb the live CAN configuration.  (29-bit 0x18DA10F1/0x18DAF110 on MB3/MB5 is an easy add.)

Register ABI: args r4-r7, return r0; r8-r14 callee-saved (pushed where used); PR saved across calls.
All multi-byte request fields are read big-endian with read32, so nothing assumes field alignment.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sblasm

ENTRY = 0xFFF88800      # PBL jumps here
STATE = 0xFFF89E00      # dl_addr @ +0, dl_rem @ +4
STACK = 0xFFF8A000      # initial r15 (grows down)
REQBUF = 0xFFF8B000     # ISO-TP reassembly buffer (room for a full 4095-byte message)
RESPBUF = 0xFFF8D000    # UDS response staging
FRAMEBUF = 0xFFF8CF00   # 8-byte scratch for one received CAN frame
PE_BASE = 0x80800000    # FACI program/erase window base (linear: PE = PE_BASE + rom_offset)
FENTRYR = 0xFFFFA902
FSTATR0 = 0xFFFFA900
# RCAN channel A (reused from the PBL's configuration)
MB0 = 0xFFFFD100        # RX mailbox, id 0x7E0  (physical diagnostic request)
MB2 = 0xFFFFD140        # TX mailbox, id 0x7E8  (physical diagnostic response)
RXPR = 0xFFFFD042       # receive-pending, low half (mailboxes 0-15); MB0 = bit0
TXPR = 0xFFFFD022       # transmit-pending, low half; MB2 = bit2
TXACK = 0xFFFFD032      # transmit-done, low half; MB2 = bit2

SOURCE = """
; ============================= entry / main loop =============================
_start:
    ldc    r15,=0xFFF8A000          ; stack
main_loop:
    bsr    isotp_recv               ; r0 = request length, bytes in REQBUF
    nop
    ldc    r4,=0xFFF8B000           ; REQBUF
    mov    r0,r5                    ; rlen
    ldc    r6,=0xFFF8D000           ; RESPBUF
    bsr    uds_dispatch
    nop
    ldc    r4,=0xFFF8D000           ; RESPBUF
    mov    r0,r5                    ; response length (always <= 7 here)
    bsr    isotp_send_sf
    nop
    bra    main_loop
    nop

; ===================== can_rx: wait for MB0 frame; r4=dest -> r0=dlc, r4+=dlc =====================
can_rx:
crx_wait:
    ldc    r1,=0xFFFFD042           ; RXPR low half
    mov.w  @r1,r0
    tst    #1,r0                    ; MB0 = bit0
    bt     crx_wait
    ldc    r1,=0xFFFFD100           ; MB0
    mov    r1,r2
    add    #0x11,r2
    mov.b  @r2,r0                   ; DLC byte
    extu.b r0,r0
    mov    #0xF,r3
    and    r3,r0                    ; dlc = low nibble
    mov    r0,r3                    ; keep dlc for return
    mov    r1,r2
    add    #8,r2                    ; src = MB0 data
    mov    r3,r6                    ; copy count
    tst    r6,r6
    bt     crx_clear
crx_copy:
    mov.b  @r2+,r0
    mov.b  r0,@r4
    add    #1,r4
    dt     r6
    bf     crx_copy
crx_clear:
    ldc    r1,=0xFFFFD042
    mov    #1,r0
    mov.w  r0,@r1                   ; clear RXPR bit0
    mov    r3,r0                    ; return dlc
    rts
    nop

; ===================== isotp_recv: reassemble a UDS request into REQBUF -> r0=len =====================
isotp_recv:
    sts.l  pr,@-r15
    mov.l  r8,@-r15                 ; r8 = REQBUF cursor
    mov.l  r9,@-r15                 ; r9 = remaining bytes (FF/CF)
    mov.l  r10,@-r15                ; r10 = total length
    ldc    r4,=0xFFF8CF00           ; FRAMEBUF
    bsr    can_rx
    nop
    ldc    r8,=0xFFF8B000           ; REQBUF
    ldc    r1,=0xFFF8CF00
    mov.b  @r1,r0                   ; PCI
    extu.b r0,r0
    mov    r0,r2
    mov    #0xFFFFFFF0,r3           ; 0xF0
    and    r3,r2                    ; frame type
    tst    r2,r2
    bt     ir_sf                    ; type 0x00 = single frame
    mov    #0x10,r3
    cmp/eq r3,r2
    bt     ir_ff                    ; type 0x10 = first frame
    mov    #0,r10                   ; unknown -> empty
    bra    ir_done
    nop
ir_sf:
    mov    r0,r10
    mov    #0xF,r3
    and    r3,r10                   ; len = PCI & 0x0F
    ldc    r2,=0xFFF8CF00
    add    #1,r2
    mov    r10,r6
    tst    r6,r6
    bt     ir_done
ir_sf_cp:
    mov.b  @r2+,r0
    mov.b  r0,@r8
    add    #1,r8
    dt     r6
    bf     ir_sf_cp
    bra    ir_done
    nop
ir_ff:
    mov    r0,r10
    mov    #0xF,r3
    and    r3,r10
    shll8  r10                      ; (PCI & 0x0F) << 8
    ldc    r1,=0xFFF8CF00
    mov    r1,r2
    add    #1,r2
    mov.b  @r2,r0
    extu.b r0,r0
    or     r0,r10                   ; total = ((PCI&0xF)<<8) | byte1
    ldc    r2,=0xFFF8CF00
    add    #2,r2
    mov    #6,r6                    ; first frame carries 6 data bytes
ir_ff_cp:
    mov.b  @r2+,r0
    mov.b  r0,@r8
    add    #1,r8
    dt     r6
    bf     ir_ff_cp
    mov    r10,r9
    add    #-6,r9                   ; remaining = total - 6
    bsr    isotp_send_fc            ; 30 00 00
    nop
ir_cf_loop:
    cmp/pl r9
    bf     ir_done
    ldc    r4,=0xFFF8CF00
    bsr    can_rx
    nop
    ldc    r2,=0xFFF8CF00
    add    #1,r2                    ; skip CF PCI byte
    mov    #7,r6                    ; up to 7 data bytes per CF
    cmp/ge r6,r9                    ; r9 >= 7 ?
    bt     ir_cf_cp
    mov    r9,r6                    ; last frame: only `remaining` bytes
ir_cf_cp:
    mov.b  @r2+,r0
    mov.b  r0,@r8
    add    #1,r8
    dt     r6
    bf     ir_cf_cp
    add    #-7,r9                   ; remaining -= 7 (drops <=0 on the last frame)
    bra    ir_cf_loop
    nop
ir_done:
    mov    r10,r0
    mov.l  @r15+,r10
    mov.l  @r15+,r9
    mov.l  @r15+,r8
    lds.l  @r15+,pr
    rts
    nop

; ===================== isotp_send_sf: r4=buf, r5=len (<=7) -> single frame on MB2 =====================
isotp_send_sf:
    ldc    r1,=0xFFFFD140           ; MB2
    mov    r1,r2
    add    #8,r2                    ; data
    mov    r5,r0
    mov.b  r0,@r2                   ; data[0] = length
    add    #1,r2
    mov    r5,r6
    tst    r6,r6
    bt     iss_dlc
iss_cp:
    mov.b  @r4+,r0
    mov.b  r0,@r2
    add    #1,r2
    dt     r6
    bf     iss_cp
iss_dlc:
    ldc    r1,=0xFFFFD140
    mov    r1,r2
    add    #0x11,r2
    mov    #8,r0
    mov.b  r0,@r2                   ; DLC = 8 (keeps CONTROL1 high byte / MBC intact)
    ldc    r1,=0xFFFFD022           ; TXPR low
    mov    #4,r0                    ; MB2 = bit2
    mov.w  r0,@r1
iss_wait:
    ldc    r1,=0xFFFFD032           ; TXACK low
    mov.w  @r1,r0
    tst    #4,r0
    bt     iss_wait
    ldc    r1,=0xFFFFD032
    mov    #4,r0
    mov.w  r0,@r1                   ; clear TXACK bit2
    rts
    nop

; ===================== isotp_send_fc: flow control 30 00 00 on MB2 =====================
isotp_send_fc:
    ldc    r1,=0xFFFFD140
    mov    r1,r2
    add    #8,r2
    mov    #0x30,r0
    mov.b  r0,@r2                   ; 0x30 CTS
    add    #1,r2
    mov    #0,r0
    mov.b  r0,@r2                   ; BS = 0
    add    #1,r2
    mov.b  r0,@r2                   ; STmin = 0
    ldc    r1,=0xFFFFD140
    mov    r1,r2
    add    #0x11,r2
    mov    #8,r0
    mov.b  r0,@r2                   ; DLC = 8
    ldc    r1,=0xFFFFD022
    mov    #4,r0
    mov.w  r0,@r1                   ; TXPR MB2
isfc_wait:
    ldc    r1,=0xFFFFD032
    mov.w  @r1,r0
    tst    #4,r0
    bt     isfc_wait
    ldc    r1,=0xFFFFD032
    mov    #4,r0
    mov.w  r0,@r1
    rts
    nop

; ===================== read32: r4=ptr -> r0 (big-endian), r4+=4 =====================
read32:
    mov.b  @r4+,r0
    extu.b r0,r0
    mov.b  @r4+,r1
    extu.b r1,r1
    shll8  r0
    or     r1,r0
    mov.b  @r4+,r1
    extu.b r1,r1
    shll8  r0
    or     r1,r0
    mov.b  @r4+,r1
    extu.b r1,r1
    shll8  r0
    or     r1,r0
    rts
    nop

; ===================== pe_enter: r4=region (0/1) -> FENTRYR =====================
pe_enter:
    ldc    r1,=0xFFFFA902
    movi20 #0xAA01,r0
    tst    r4,r4
    bt     pe_en0
    movi20 #0xAA02,r0
pe_en0:
    mov.w  r0,@r1
    rts
    nop

; ===================== pe_exit =====================
pe_exit:
    ldc    r1,=0xFFFFA902
    mov    #0,r0
    mov.w  r0,@r1
    rts
    nop

; ===================== fcu_wait: spin until FSTATR0.FRDY=1 =====================
fcu_wait:
    ldc    r6,=0xFFFFA900
fcu_wl:
    mov.b  @r6,r0
    extu.b r0,r0
    tst    #0x80,r0
    bt     fcu_wl
    rts
    nop

; ===================== fcu_erase_blk: r4=PE addr =====================
fcu_erase_blk:
    sts.l  pr,@-r15
    mov    #0x20,r0
    mov.b  r0,@r4
    mov    #0xFFFFFFD0,r0           ; 0xD0
    mov.b  r0,@r4
    bsr    fcu_wait
    nop
    lds.l  @r15+,pr
    rts
    nop

; ===================== fcu_prog256: r4=PE addr, r5=src ptr =====================
fcu_prog256:
    sts.l  pr,@-r15
    mov    #0xFFFFFFE8,r0           ; 0xE8
    mov.b  r0,@r4
    movi20 #0x80,r0                 ; N = 128 words = 256 bytes
    mov.b  r0,@r4
    movi20 #128,r3
    mov    r4,r2
    mov    r5,r1
fcu_pl:
    mov.w  @r1+,r0
    mov.w  r0,@r2
    add    #2,r2
    dt     r3
    bf     fcu_pl
    mov    #0xFFFFFFD0,r0           ; 0xD0
    mov.b  r0,@r4
    bsr    fcu_wait
    nop
    lds.l  @r15+,pr
    rts
    nop

; ===================== blk_size: r4=off -> r0=EB size =====================
blk_size:
    movi20 #0x10000,r1
    cmp/hs r1,r4
    bf     blk_8k
    ldc    r1,=0x000A0000
    cmp/hs r1,r4
    bf     blk_64k
    movi20 #0x20000,r0              ; >=0xA0000 : 128 KB
    rts
    nop
blk_64k:
    movi20 #0x10000,r0              ; 0x10000..0x9FFFF : 64 KB
    rts
    nop
blk_8k:
    movi20 #0x2000,r0               ; <0x10000 : 8 KB
    rts
    nop

; ===================== region_of: r4=off -> r0=region (0/1) =====================
region_of:
    ldc    r1,=0x00100000
    mov    #0,r0
    cmp/hs r1,r4
    bf     reg_d
    mov    #1,r0
reg_d:
    rts
    nop

; ===================== erase_range: r4=off, r5=len =====================
erase_range:
    sts.l  pr,@-r15
    mov.l  r8,@-r15
    mov.l  r9,@-r15
    mov    r4,r8
    mov    r5,r9
er_loop:
    cmp/pl r9
    bf     er_done
    mov    r8,r4
    bsr    region_of
    nop
    mov    r0,r4
    bsr    pe_enter
    nop
    ldc    r1,=0x80800000
    mov    r8,r4
    add    r1,r4                    ; PE addr = PE_BASE + off
    bsr    fcu_erase_blk
    nop
    bsr    pe_exit
    nop
    mov    r8,r4
    bsr    blk_size
    nop
    add    r0,r8
    sub    r0,r9
    bra    er_loop
    nop
er_done:
    mov.l  @r15+,r9
    mov.l  @r15+,r8
    lds.l  @r15+,pr
    rts
    nop

; ===================== uds_dispatch: r4=req, r5=rlen, r6=resp -> r0=rlen =====================
uds_dispatch:
    sts.l  pr,@-r15
    mov.l  r8,@-r15
    mov.l  r9,@-r15
    mov.l  r10,@-r15
    mov.l  r11,@-r15
    mov.l  r12,@-r15
    mov.l  r13,@-r15
    mov.l  r14,@-r15
    mov    r4,r8                    ; req base
    mov    r6,r10                   ; resp base
    mov    r6,r9                    ; resp write ptr
    mov    r5,r12                   ; rlen
    mov.b  @r8,r0
    extu.b r0,r0
    mov    r0,r11                   ; sid
    mov    #0x31,r1
    cmp/eq r1,r0
    bt     ud_31
    mov    #0x34,r1
    cmp/eq r1,r0
    bt     ud_34
    mov    #0x36,r1
    cmp/eq r1,r0
    bt     ud_36
    mov    #0x37,r1
    cmp/eq r1,r0
    bt     ud_37
    mov    #0x3E,r1
    cmp/eq r1,r0
    bt     ud_3e
    bra    ud_nrc
    nop

ud_3e:
    mov    #0x7E,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_37:
    bsr    pe_exit
    nop
    mov    #0x77,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_31:
    mov    r8,r1
    add    #2,r1
    mov.b  @r1,r0                   ; routineId hi
    extu.b r0,r0
    mov    #0xFFFFFFFF,r2           ; 0xFF
    extu.b r2,r2
    cmp/eq r2,r0
    bt     ud_31_ff
    bra    ud_31_fin
    nop
ud_31_ff:
    mov    r8,r4
    add    #4,r4
    bsr    read32
    nop
    mov    r0,r7                    ; addr
    bsr    read32
    nop
    mov    r7,r4
    mov    r0,r5                    ; len
    bsr    erase_range
    nop
    mov    #0x71,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #1,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0xFFFFFFFF,r0           ; 0xFF
    mov.b  r0,@r9
    add    #1,r9
    mov    #0,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop
ud_31_fin:
    mov    #0x71,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #1,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #3,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #4,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_34:
    mov    r8,r4
    add    #3,r4
    bsr    read32
    nop
    mov    r0,r7                    ; dl_addr
    bsr    read32
    nop                            ; r0 = dl_len
    ldc    r1,=0xFFF89E00
    mov.l  r7,@r1
    mov    r1,r3
    add    #4,r3
    mov.l  r0,@r3
    mov    r7,r4
    bsr    region_of
    nop
    mov    r0,r4
    bsr    pe_enter
    nop
    mov    #0x74,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0x20,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #1,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #2,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_36:
    mov    r12,r14
    add    #-2,r14                  ; data bytes = rlen - 2
    mov    r8,r13
    add    #2,r13                   ; src = req+2
ud_36_loop:
    movi20 #256,r2
    cmp/hs r2,r14
    bf     ud_36_done
    ldc    r1,=0xFFF89E00
    mov.l  @r1,r0                   ; dl_addr
    ldc    r2,=0x80800000
    add    r2,r0
    mov    r0,r4                    ; PE addr
    mov    r13,r5                   ; src
    bsr    fcu_prog256
    nop
    movi20 #256,r2
    ldc    r1,=0xFFF89E00
    mov.l  @r1,r0
    add    r2,r0
    mov.l  r0,@r1                   ; dl_addr += 256
    add    r2,r13                   ; src += 256
    sub    r2,r14                   ; data -= 256
    bra    ud_36_loop
    nop
ud_36_done:
    mov    #0x76,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    r8,r1
    add    #1,r1
    mov.b  @r1,r0                   ; seq
    extu.b r0,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_nrc:
    mov    #0x7F,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    r11,r0
    mov.b  r0,@r9
    add    #1,r9
    mov    #0x11,r0
    mov.b  r0,@r9
    add    #1,r9
    bra    ud_ret
    nop

ud_ret:
    mov    r9,r0
    sub    r10,r0
    mov.l  @r15+,r14
    mov.l  @r15+,r13
    mov.l  @r15+,r12
    mov.l  @r15+,r11
    mov.l  @r15+,r10
    mov.l  @r15+,r9
    mov.l  @r15+,r8
    lds.l  @r15+,pr
    rts
    nop
"""


def build(org=ENTRY):
    """Assemble the SBL. Returns (bytes, labels) with absolute label addresses."""
    a = sblasm.Asm(org).feed(SOURCE)
    code = a.assemble()
    return code, a.labels


if __name__ == '__main__':
    code, labels = build()
    print("SBL assembled: %d bytes @ %08X" % (len(code), ENTRY))
    for name in ('_start', 'main_loop', 'can_rx', 'isotp_recv', 'isotp_send_sf', 'isotp_send_fc',
                 'read32', 'pe_enter', 'fcu_prog256', 'erase_range', 'uds_dispatch', 'ud_ret'):
        print("  %-14s %08X" % (name, labels[name]))
