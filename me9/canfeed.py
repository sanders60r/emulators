"""Frames from the other modules (ABS, CEM, gearbox, steering angle, ...) for the P1 ME9 bench,
laid out from each program's own CAN receive tables, as car/canmap does for ME7.

How the P1 CAN driver receives (worked out on P010E500, see ME9_CAN.md):
  * every receive buffer has a RAM copy of its 8 data bytes (receive object +0);
  * every signal has a descriptor of 0x14 bytes in flash (0x1E04xx-0x1E0Exx):
        +0   RAM byte of the signal (first byte, big endian for 16-bit signals)
        +4   RAM byte holding the signal's update bit
        +8   network (the driver's RAM block)
        +0xC mask, +0xD shift, +0xE update-bit mask, +0x10 size (1 or 2 bytes)
    The application takes a signal in only while its update bit is set: frames of zeros, or of
    any constant, leave the wheel speeds, the vehicle speed and the rest unread, and the
    "signal missing" faults stay.

  python canfeed.py --discover [program ...]
      boots each program, lets CAN reach its normal set-up, sends one tagged frame into every
      (non-diagnostic) receive buffer, finds where the tag lands in RAM, then finds the
      descriptors pointing into those copies. Writes can_rx_layout.json next to this file.
      All 8 P1 programs come out the same: 17 receive ids, 45 described signals on 12 of them.

  attach(prog) -> fn(toucan.CanBus) for enginerun.run(can=...): every id the ECU listens to gets
      its frame every 20 ms from the moment it is armed.

Frame contents (FILL, VALUES): the car standing at idle, every update bit set.
  * vehicle speed 0 on both sources (0x02104136 bytes 6-7, 0x1AA0002A bytes 1-2); with the
    0xAAAA filler the ECU computed 437 km/h and set the vehicle-speed plausibility faults;
  * the four wheel speeds 0 (0x01C04026, 16-bit each, update bit 0x80 in each high byte);
  * the CEM time word 0x0010 (0x0100082C bytes 6-7; 0xFFFF means "not available");
  * every other byte 0xAA, 0x1AA0002A 0xFF. These carry status and quality bits that no
    descriptor above covers; with 0x00 or 0x55 there the ECU sets 0x8026E8 / 0x80272C / 0x802782
    (E500 numbering), with 0xAA it does not. They are found by trial, not decoded.
The CEM immobiliser answer is not modelled (enginerun holds its "answer matched" bits).
"""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUT = os.path.join(HERE, 'can_rx_layout.json')
DIAG = {0x000FFFFE, 0x18DA10F1, 0x18DB33F1}

FILL = {None: 0xAA, 0x1AA0002A: 0xFF}
VALUES = [  # (ident, first byte, raw bytes, meaning)
    (0x02104136, 6, b'\x00\x00', 'vehicle speed, source 1'),
    (0x1AA0002A, 1, b'\x00\x00', 'vehicle speed, source 2'),
    (0x01C04026, 0, bytes(8), 'wheel speeds LF RF LR RR'),
    (0x0100082C, 6, b'\x00\x10', 'CEM time'),
    (0x1BE0493C, 0, b'\x01\xAA\x00\x01\x86\xA0',
     'multiplexed: byte 0 = 1 selects the 32-bit value in bytes 2-5 (P010E500 0x11EF34: '
     '-0x49F4 = value / 10; 0xFFFFFFFF = not available). With FILL (mux 0xAA) it stayed '
     'unavailable and the programs set fault path 0x9C (0x14A84C). 100000 sent; meaning '
     'not decoded'),
    (0x1920002A, 5, b'\xAB', 'byte 5 bits 0-1 = 3: state of the signal P010E500 checks against a '
                             'switch input once the PWM pedal is read (desc 0x1E0548, fault 0x8A)'),
]


# --- discovery -----------------------------------------------------------------------------

def discover_bases(bus, b, run):
    """{(module, ident, ext): RAM address of its data copy}. run(n) advances the CPU n clocks."""
    import me9hw
    out = {}
    lst = [(m, i, e) for m in 'AB' for _, i, e, _ in bus.m[m].listening() if i not in DIAG]
    ram = [(0x7FC000, 0x800000), (0x800000, 0x808000)]
    for n, (m, i, e) in enumerate(lst):
        tag = bytes([0xC3, 0x3C, n, 0xA5, 0x5A, n ^ 0xFF, 0x96, 0x69])
        bus.m[m].inject(i, tag, e)
        run(me9hw.CPU_HZ // 50)
        for lo, hi in ram:
            k = bytes(b.rd8(a) for a in range(lo, hi)).find(tag)
            if k >= 0: out[(m, i, e)] = lo + k; break
    return out


def descriptors(flash, bases):
    """[(base, sig_byte, update_byte, mask, shift, update_mask, size)] for every descriptor in
    flash whose signal and update-bit bytes both fall inside one RAM copy."""
    spans = sorted(bases.values())
    def owner(a):
        for s in spans:
            if s <= a < s + 8: return s
        return None
    out = set()
    for a in range(0, min(len(flash), 0x200000) - 0x14, 4):
        p0, p1, net = struct.unpack_from('>III', flash, a)
        if not (0x7F8000 <= net < 0x808000): continue
        s0 = owner(p0)
        if s0 is None or owner(p1) != s0: continue
        mask, shift, ubm, size = flash[a + 0xC], flash[a + 0xD], flash[a + 0xE], flash[a + 0x10]
        if mask == 0 or size not in (1, 2) or shift > 7 or ubm == 0 or ubm & (ubm - 1): continue
        out.add((s0, p0, p1, mask, shift, ubm, size))
    return sorted(out)


def discover(path, prog):
    """Layout of one program: {ident: {module, ext, ram, signals: [[byte, mask, shift, size,
    update_byte, update_mask]]}} with byte offsets inside the frame."""
    import boot, me9hw, engine, enginerun, toucan
    flash = open(path, 'rb').read()
    cpu, regs, b, hw = boot.build(path, core='c')
    engine.Qadc(regs, enginerun.IDLE_VOLTS); engine.Mios(cpu, regs)
    eng = engine.CrankModel(cpu, regs, hw, rpm=0)
    bus = toucan.CanBus(cpu, regs, hw); eng.ticks.append(bus.step)
    cpu.run(me9hw.CPU_HZ // 2)
    ca = (cpu.r[13] + enginerun.find_can_immo(flash)) & 0xFFFFFFFF
    eng.ticks.append(lambda: b.wr8(ca, b.rd8(ca) | 0x60))       # CAN in its normal set-up
    cpu.run(me9hw.CPU_HZ)
    bases = discover_bases(bus, b, cpu.run)
    descs = descriptors(flash, bases)
    out = {}
    for (m, i, e), base in sorted(bases.items(), key=lambda x: x[1]):
        sig = [[p0 - base, mask, shift, size, p1 - base, ubm]
               for s0, p0, p1, mask, shift, ubm, size in descs if s0 == base]
        out['0x%08X' % i] = dict(module=m, ext=bool(e), ram='0x%X' % base, signals=sig)
    return out


# --- frames --------------------------------------------------------------------------------

def load_layout(prog):
    return json.load(open(LAYOUT))[prog]


def frames(layout):
    """{ident: 8 data bytes} from one program's layout and FILL / VALUES."""
    out = {}
    for k, v in layout.items():
        i = int(k, 16)
        d = bytearray([FILL.get(i, FILL[None])] * 8)
        for ident, at, raw, _ in VALUES:
            if ident == i: d[at:at + len(raw)] = raw
        for byte, mask, shift, size, ub, ubm in v['signals']:
            d[ub] |= ubm
        out[i] = bytes(d)
    return out


PEDAL_ID = 0x0110483C


def pedal_frame(base, duty, clutch=0.0):
    """0x0110483C with the second pedal signal (P010E500 0x120B3C, descriptors 0x1E0C14 /
    0x1E0C28): byte 6 bits 0-1 + byte 7 = 10-bit pedal duty (x 1024, the same units as the
    PWM measurement 0x11E7A0), byte 6 bits 3-4 = its state (3 = valid; the program takes the
    value only then, 0xB7EAC), byte 6 bit 2 = its update bit. The same frame carries the clutch
    pedal (P010E300 0x120E64, descriptors 0x1E0C3C / 0x1E0C50): bytes 4-5 = 10-bit position
    (x 1000 = fully pressed; the program scales it to 0-255, CLUCAN), byte 4 bit 2 its update
    bit, byte 6 bits 6-7 its state (3). With the FILL bytes it read 68 % and state 2.
    Without the second pedal signal the program's pedal plausibility (0x48A1 bit 0) holds the
    pedal angle wped_w at 0 whatever the PWM says.
    On by default with the CAN feed (Me9Car(pedal=False) or enginerun ME9_PEDAL=0 to leave it
    out): wped_w follows the PWM duty (P010E500: 20 % -> 17.5 %, 30 % -> 36 %, 60 % ->
    92 %). The clutch needed two more things, else 7 of the 8 programs set KUPPL: the clutch
    pedal switch (clutch_switch) and a travel within the sensor's range (driver_clutch).
    P010E500 also wants byte 5 of 0x1920002A valid (VALUES). Without the pedal feed the frame
    is FILL and the pedal angle 0."""
    v = max(0, min(1023, int(round(duty * 1024))))
    d = bytearray(base)
    d[1] = (d[1] & 0xE0) | 8                     # 5-bit state 8 (FILL gives 10): the program reads
                                                 # its PWM pedal only at 6-9 (0x14C6BC, 0x120A1C)
    d[6] = (d[6] & 0x20) | 0xC0 | 0x18 | 0x04 | v >> 8
    d[7] = v & 0xFF
    c = max(0, min(1000, int(round(clutch * 1000))))
    d[4] = (d[4] & 0xF8) | 0x04 | c >> 8         # clutch pedal position, update bit
    d[5] = c & 0xFF
    return bytes(d)


CLUTCH_PIN = 0x7045C0     # TPU3 B channel 12 parameter word 0: bit 15 = pin level (DIO)


def clutch_switch(regs, clutch=lambda: 0.0, cpu=None):
    """The clutch pedal switch, which the programs cross-check against the CAN clutch position
    (P010E300 0x13D88C: position >= 80 % (CAL 204/255) needs the switch pressed, below 60 %
    (154/255) released; else KUPPL). It is read as TPU3 B channel 12 (pin table at r13-0x402C,
    pin 28: 0x7045C0 bit 15 -> input word 0x7F9A00 bit 28 -> -0x57D3, -0x5823 = pressed). The
    bench never wrote it, so it read 0 = pressed; with the CAN clutch at 0 that contradicts.
    Pin high = released. driver_clutch(rpm) is the driver: pressed while cranking, released
    otherwise. P010C900 / CA10 / BB00 set KUPPL at
    once if the engine is cranked with the clutch released. The pin's parameter word is RAM that
    the boot tests (read-back), so the level is only put in after 0.5 s (cpu given).
    """
    import me9hw
    def rd(a, n):
        v = regs._raw(a, n)
        if cpu is not None and cpu.icount < me9hw.CPU_HZ // 2: return v   # the boot tests this RAM
        up = 0x8000 if clutch() < 0.7 else 0
        return (v & ~0x8000 | up) if n == 2 else (v & 0x7F | up >> 8)
    regs.rhook[CLUTCH_PIN] = rd


# Clutch travel the sensor reports at rest / floored. P010C900 / CA10 / BB00 take byte
# travel*256 and, once warm (0x4535 > CAL 0x1D509F), want it within CAL 18..245 (CA10
# 0x1D5081..83: below 5 -> KUPPL bit 0x40, 5..17 -> 0x10, above 245 -> 0x20).
CLUTCH_UP, CLUTCH_DOWN = 0.1, 0.9


def driver_clutch(rpm_fn):
    """fn() -> clutch travel 0..1: pressed while cranking (0 < rpm < 600), released otherwise
    (held longer, e.g. through a key-on second, the programs set "pressed too long")."""
    return lambda: CLUTCH_DOWN if 0 < rpm_fn() < 600 else CLUTCH_UP


def attach(prog, period=0.02, pedal=None):
    """fn(bus) for enginerun.run(can=...): each id gets its frame from the moment it is armed.
    pedal: fn() -> pedal duty 0..1 (the PWM pedal's); the second pedal signal on 0x0110483C
    then follows it (or bus.pedal, if set before the frame is armed). Without either that signal
    stays as FILL (state 1, not valid)."""
    fr = frames(load_layout(prog))
    def hook(bus):
        added = set(); step = bus.step
        def stepper():
            for m in 'AB':
                for _, ident, ext, _ in bus.m[m].listening():
                    if (m, ident) in added or ident not in fr: continue
                    added.add((m, ident))
                    fn = None
                    src = pedal or getattr(bus, 'pedal', None)
                    if ident == PEDAL_ID and src is not None:
                        cl = getattr(bus, 'clutch', None) or (lambda t: 0.0)
                        base = fr[ident]; fn = lambda t, base=base: pedal_frame(base, src(), cl(t))
                    bus.add(m, ident, fr[ident], period, ext, fn=fn)
            step()
        bus.step = stepper
    return hook


def _disc_job(a):
    return a[0], discover(a[1], a[0])


if __name__ == '__main__':
    sys.path.insert(0, HERE)
    if sys.argv[1:2] != ['--discover']: sys.exit(__doc__)
    import enginerun, multiprocessing
    P = dict(enginerun.programs())
    progs = sys.argv[2:] or list(P)
    old = json.load(open(LAYOUT)) if os.path.exists(LAYOUT) else {}
    with multiprocessing.Pool(min(10, len(progs))) as pool:
        for prog, lay in pool.imap_unordered(_disc_job, [(p, P[p]) for p in progs]):
            old[prog] = lay
            print(prog, len(lay), 'ids', sum(len(v['signals']) for v in lay.values()), 'signals', flush=True)
    json.dump(dict(sorted(old.items())), open(LAYOUT, 'w'), indent=1)
