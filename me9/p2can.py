"""Module frames for the 3X25T00 (P020G200, P2 V70 2.5T) bench, from its own receive tables.

Layout: can_rx_layout_p2.json, made by `python canrx.py IMAGE P020G200 --json can_rx_layout_p2.json`
(the RAM copy of each receive buffer, found by a tagged frame, and the signal descriptors that
point into it). The P2 driver is the P1 one with 11-bit identifiers: descriptors carry update
bits (+4 update byte, +0xE mask), and a signal is taken in only while its bit is set, so the
frames are built like canfeed.frames: FILL bytes with every update bit set.

Receive ids: A 0x70 0x83 0x117 0x127 0x150 0x160 0x1D1 0x1FF 0x20A 0x318 0x335 0x340 0x39B 0x3EE
0x496 0x4A3; B 0x120 0x369 0x3F2; C 0x94 0x105 0x148 0x149 0x2FA 0x400 0x405 0x471 0x631
(diagnostics 0x7DF / 0x7E0 on A and C).

**0x70 is not sent.** It is the one frame that moves the program's immobiliser state machine
(state byte r13-0x279E, code 0xFAB80-0xFCF68): fed alone it takes the state straight to 10 and
changes the variables at r13-0x4A2C..-0x4A29 and r13+0x44A9..+0x44B0; no other frame changes
them (canrx bench, nothing held, 4 s). The bench does not model the immobiliser exchange.

**Key state and pedal (16 Dec 2026).** 0x160 byte 5 bits 2-6 (descriptor 0x1E0DC4, update bit
byte 5 bit 7) is the key/power state, r13-0x4B99. The pedal module needs it at 6..9 (cal
0x1D4B0F/0x1D4B10) before it reads either pedal sensor (r13-0x56FA, 0x147120); with the FILL 0
both sensors read 0 and wped_w stays 0. KEY_STATE = 7 is sent. Fed with it, the immobiliser
variables above do not change (r13-0x279E 6, -0x4A2C..-0x4A29, +0x44A9 as without it).
The pedal is like P1's: sensor 1 is the PWM input (0x2CA38 channel 0 -> r13-0x4712, x1024),
sensor 2 comes over CAN: 0x117 byte 2 bits 0-1 + byte 3 = 10-bit duty x1024 (descriptor
0x1E0658, update bit byte 4 bit 6; 0x121848 -> r13-0x4A0C -> -0x4A12 -> -0x470A at 0xB9D98).
The two must agree (|s1 - s2| <= cal r2-0x1EA8, 0xAAE24); a mismatch latches r13-0x535E bit 7
(0xAB294) and holds wped_w at 0 until power-off. With bus.pedal set (enginerun sets it to the
PWM duty), 0x117 carries the same duty.

attach(prog) -> fn(toucan.CanBus) for enginerun.run(can=...): each id gets its frame every 20 ms
from the moment it is armed.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUT = os.path.join(HERE, 'can_rx_layout_p2.json')
NOT_SENT = {0x70}
KEY_STATE = 7        # 0x160 byte 5 bits 2-6: the pedal module wants 6..9 (see above)
OVER = {}            # ident -> bytes, after FILL and update bits (see ME9_CAN.md, 3X25T00)


def layout(prog='P020G200'):
    return {k: v for k, v in json.load(open(LAYOUT))[prog].items() if v['ram']}


FILL = 0x00         # 0xAA (canfeed's P1 filler) sets 4 paths here, through the contents of 0x1FF
                     # (0x802974), 0x340 (0x802980, 0x8029B6) and 0x471 (0x8029FC); 0x00 sets none


def frames(prog='P020G200', fill=None, over=None):
    lay = layout(prog)
    out = {}
    for k, v in lay.items():
        i = int(k, 16)
        d = bytearray([FILL if fill is None else fill] * 8)
        for byte, mask, shift, size, ub, ubm in v['signals']:
            d[ub] |= ubm
        if i == 0x160: d[5] = (d[5] & 0x83) | KEY_STATE << 2
        out[i] = bytes(d[:v.get('dlc', 8)])
    for src in (OVER, over or {}):
        for i, raw in src.items():
            out[i] = raw if callable(raw) else bytes(raw)
    return out


def pedal_frame(base, duty):
    """0x117 with the second pedal signal: byte 2 bits 0-1 + byte 3 = 10-bit duty x1024,
    byte 4 bit 6 its update bit."""
    v = max(0, min(1023, int(round(duty * 1024))))
    d = bytearray(base)
    d[2] = (d[2] & 0xFC) | v >> 8; d[3] = v & 0xFF; d[4] |= 0x40
    return bytes(d)


def attach(prog='P020G200', period=0.02, fill=None, over=None, skip=()):
    fr = frames(prog, fill, over)
    def hook(bus):
        added = set(); step = bus.step
        ped = getattr(bus, 'pedal', None)
        def stepper():
            for m in 'ABC':
                for _, ident, ext, _ in bus.m[m].listening():
                    if (m, ident) in added or ident not in fr or ident in NOT_SENT or ident in skip:
                        continue
                    added.add((m, ident))
                    fn = (lambda t, b0=fr[ident]: pedal_frame(b0, ped())) if ident == 0x117 and ped else None
                    bus.add(m, ident, fr[ident], period, ext, fn)
            step()
        bus.step = stepper
    return hook
