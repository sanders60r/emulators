"""Ford module frames for the Focus RS ME9 (PS50F100, I525PFO3, 0261209476) on the bench.

The program is a Bosch ME9 with Ford's CAN layer: 11-bit identifiers, TouCAN A = HS-CAN
(receives 0x46 0x80 0x190 0x211 0x430 0x433 0x4B0 0x4F2), TouCAN B a second bus (receives 0x212,
diagnostics on 0x7DF / 0x7E0). Receive layout from canrx.py (out/canrx_focus.json):

  id     len  RAM copy  what reads it
  0x46    8   0x7FDE20  a request/answer protocol: byte 0 is looked up in a 6-entry command
                        table (0xEB680) by 0xA3740, which answers through 0x10B914. Not sent here:
                        it is a challenge/answer exchange and may be the PATS immobiliser, which
                        this bench does not model (and must not stand in for).
  0x80    7   0x7FDDE8  16-bit signals (descriptor 0x1E0660)
  0x190   8   0x7FDDF0  bit and 2-bit status fields (0x11A6A0-0x11A760)
  0x211   8   0x7FDDF8  status bits, byte 4-7 fields
  0x430   2   0x7FDE00  one byte field (0x1E0BEC)
  0x433   8   0x7FDE08  status fields (0x119AE0-0x119E50)
  0x4B0   8   0x7FDE10  four 16-bit values (0x11A410-0x11A580): wheel speeds
  0x4F2   4   0x7FDE18  bytes 0-2: a 20-bit counter (0x119D14): odometer
  0x212   8   0x7FDE70  (bus B) status bits in byte 0 and byte 3

Ford's descriptors have no update bits (+0 RAM byte, +4 network, +8 mask, +9 shift, +0xC size),
and the driver drops a frame whose length is not the table's (TouCAN code stays full).

attach() -> fn(toucan.CanBus) for enginerun.run(can=...): every id except 0x46 gets its frame
every 20 ms from the moment it is armed. Contents: FRAMES (found by the fault runs in
ME9_programs.md, "PS50F100").
"""
NOT_SENT = {0x46}
DLC = {0x80: 7, 0x190: 8, 0x211: 8, 0x430: 2, 0x433: 8, 0x4B0: 8, 0x4F2: 4, 0x212: 8}
FILL = 0x00
FRAMES = {           # ident -> bytes (overrides FILL)
    # byte 1 bits 0-1 (descriptor 0x1E064C) must not be 0: with 0x433 all zero the program sets
    # fault paths 0x80260A / 0x80260C; 1 or 2 there clears them (3, or bits 2-5 of byte 1, set them)
    0x433: bytes([0, 1, 0, 0, 0, 0, 0, 0]),
}


def frames(fill=None, over=None):
    f = FILL if fill is None else fill
    out = {i: bytes([f] * n) for i, n in DLC.items()}
    out.update(FRAMES)
    if over: out.update(over)
    return out


def attach(prog='PS50F100', period=0.02, fill=None, over=None, skip=()):
    fr = frames(fill, over)
    def hook(bus):
        added = set(); step = bus.step
        def stepper():
            for m in 'AB':
                for _, ident, ext, _ in bus.m[m].listening():
                    if (m, ident) in added or ident not in fr or ident in NOT_SENT or ident in skip:
                        continue
                    added.add((m, ident))
                    bus.add(m, ident, fr[ident], period, ext)
            step()
        bus.step = stepper
    return hook
