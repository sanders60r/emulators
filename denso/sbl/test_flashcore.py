"""Prove the SBL flash-core on the real SH-2A core: assemble a driver that enters ROM P/E, erases a
64 KB block, programs 256 bytes, waits on FRDY, exits -- and run it from RAM (0xFFF88800, where the
PBL stages the SBL) against the emulated 13A200 image with DENSO_FLASH_WRITE on. Verifies the shared
program image is erased then programmed, i.e. the SBL's FACI sequence drives the modelled hardware."""
import os, sys
os.environ['DENSO_HW'] = 'py'          # Python peripherals (incl. the FCU); CPU is the C core either way
os.environ['DENSO_FLASH_WRITE'] = '1'  # emulator-only code-flash harness ON
HERE = os.path.dirname(os.path.abspath(__file__))
DENSO = os.path.dirname(HERE)
sys.path.insert(0, DENSO); sys.path.insert(0, HERE)
import sblasm, sh7254

SBL  = 0xFFF88800          # where the PBL jumps
SRC  = 0xFFF89000          # 256-byte source buffer in RAM
DONE = 0xFFF89F00          # driver writes 0xC0DE here when finished
OFF  = 0x10000             # target ROM offset (EB08, a 64 KB block, clear of vectors)
PE   = 0x80800000 + OFF    # its program/erase-window address

SRC_PATTERN = bytes((i * 7 + 0x11) & 0xFF for i in range(256))

DRIVER = """
    ; --- enter ROM P/E region 0 (FENTRYR = FEKEY | FENTRY0) ---
    lea    r1,=0xFFFFA902
    movi20 #0xAA01,r0
    mov.w  r0,@r1

    ; --- block erase at PE (20h, D0h) ---
    lea    r2,=%(PE)#x
    mov    #0x20,r0
    mov.b  r0,@r2
    mov    #0xFFFFFFD0,r0          ; 0xD0
    mov.b  r0,@r2
    bsr    wait_rdy
    nop

    ; --- program 256 bytes from SRC (E8h, N=128 words, data..., D0h) ---
    lea    r2,=%(PE)#x
    mov    #0xFFFFFFE8,r0          ; 0xE8
    mov.b  r0,@r2
    movi20 #0x80,r0                ; N = 128 words = 256 bytes
    mov.b  r0,@r2
    lea    r4,=%(SRC)#x
    movi20 #128,r3                 ; count (mov #128 would sign-extend 0x80 -> -128)
prog_loop:
    mov.w  @r4,r0
    mov.w  r0,@r2
    add    #2,r4
    add    #2,r2
    dt     r3
    bf     prog_loop
    lea    r2,=%(PE)#x            ; D0h to the block's PE base
    mov    #0xFFFFFFD0,r0
    mov.b  r0,@r2
    bsr    wait_rdy
    nop

    ; --- exit P/E ---
    lea    r1,=0xFFFFA902
    mov    #0,r0
    mov.w  r0,@r1

    ; --- signal done ---
    lea    r5,=%(DONE)#x
    movi20 #0xC0DE,r0
    mov.w  r0,@r5
halt:
    bra    halt
    nop

    ; --- wait_rdy: spin until FSTATR0.FRDY (bit7) = 1 ---
wait_rdy:
    lea    r6,=0xFFFFA900
wr_loop:
    mov.b  @r6,r0
    extu.b r0,r0
    tst    #0x80,r0               ; T=1 while FRDY clear (not ready)
    bt     wr_loop
    rts
    nop
""" % dict(PE=PE, SRC=SRC, DONE=DONE)


def main():
    import corecheck
    reason = corecheck.missing()         # clean SKIP on a clone without the native SH-2A core
    if reason:
        print('SKIP (%s)' % reason)
        return 0
    code = sblasm.asm(DRIVER, SBL)
    print("driver assembled: %d bytes @ %08X" % (len(code), SBL))

    # The image is only an inert flash substrate: the SBL runs from RAM and erases/programs
    # its own block, so a deterministic 2 MB buffer gives identical coverage with no firmware
    # dependency -- this test is genuinely firmware-free (core tier). The non-0xFF fill also
    # keeps the pre-erase bytes different from the programmed pattern (the "erase happened" check).
    img = bytes((i * 11 + 0x5A) & 0xFF for i in range(sh7254.FLASH_END))
    ch = sh7254.Chip(img, hw=False)
    bus = ch.bus

    def ram_put(addr, data):
        o = addr - sh7254.RAM0
        bus.ram[o:o + len(data)] = data

    ram_put(SBL, code)
    ram_put(SRC, SRC_PATTERN)
    ram_put(DONE, b'\x00\x00')

    before = bytes(bus.flash[OFF:OFF + 16])
    ch.cpu.pc = SBL
    ch.cpu.r[15] = 0xFFF87F00
    ch.cpu.sr = ch.cpu.sr | 0xF0          # mask interrupts, as the PBL does before the jump

    done = False
    for _ in range(400):                  # up to ~400k instructions in 1k chunks
        ch.cpu.run(1000)
        if int.from_bytes(bus.ram[DONE - sh7254.RAM0:DONE - sh7254.RAM0 + 2], 'big') == 0xC0DE:
            done = True; break

    prog = bytes(bus.flash[OFF:OFF + 256])
    tail_ff = all(b == 0xFF for b in bus.flash[OFF + 256:OFF + 0x200])
    ok = done and prog == SRC_PATTERN and tail_ff
    print("done flag:        %s (icount=%d)" % (done, ch.cpu.icount))
    print("erase happened:   %s (before=%s now=%s)" % (before != prog, before.hex(), prog[:16].hex()))
    print("programmed match: %s" % (prog == SRC_PATTERN))
    print("block tail still FF (0x100..0x200): %s" % tail_ff)
    print("FCU code_writes:  %s" % (bus.fcu.code_writes,))
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
