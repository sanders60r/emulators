# ME9 CAN on the bench (TouCAN model), 15 Dec 2026

`me9/toucan.py`: the three TouCAN modules (A 0x707080, B 0x707480, C 0x707880).
`toucan.CanBus(cpu, regs, hw)` builds them; `CrankModel.ticks` calls `CanBus.step()` every 1 ms;
`enginerun.run(..., can=fn)` turns it on (fn(CanBus) adds periodic frames).

- Transmit: a buffer set to CODE 0xC / 0xE is sent at once, CODE -> 0x8, IFLAG bit set, `on_tx`
  listeners called. Before this every transmit stayed pending (3X25T00: TouCAN B MB0-10 all at
  code C after 3 s; P010E500 polled IFLAG at 0x911D0 115,000 times in 3 s).
- Receive: `inject(id, data, ext)` fills the first empty buffer whose ID matches under its mask
  (RXGMSK / RX14MSK / RX15MSK), CODE 0x2 (0x6 on overrun), IFLAG, and the interrupt level from
  CANICR when IMASK allows (the P1 programs poll: IMASK = 0).
- `rx_ids`: every identifier a buffer was ever armed for; `summary()` lists sent / armed / dropped.

## P1 programs (P010E500 checked): D2 on CAN works

TouCAN A and B use 29-bit identifiers. B MB0 listens to the D2 request id 0x000FFFFE; the ECU
answers on A with 0x00400021. Sent like Antler sends them (`C8+n, 7A, request...`):

| request | answer |
|---|---|
| `AA 20 10 64` (register identifier 0x1064) | `CB 7A EA 20` |
| `AA 50 7F B0 AA 01` (register address 0x7FB0AA, 1 byte) | `CB 7A EA 50` |
| `A6 F0 00 01` (read the record) | `8F 7A E6 F0 00 01 ...` then the series frames |

So the emulated P010E500 already serves Antler's ME9 logging requests; the virtual J2534 (C3)
only has to carry frames between Antler and `CanBus`.

Receive identifiers armed at start (P010E500 and P010BB00 alike):
A 0x0100082C 0x0110483C 0x01C04026 0x02000026 0x02104136 0x02804026 0x02C00020 0x1B700030,
diagnostics 0x18DA10F1 / 0x18DB33F1; B 0x01800022 0x0340412E 0x19000026 0x1920002A 0x1A200020
0x1AA0002A 0x1AE0092C 0x1BA0493C 0x1BE0493C, D2 0x000FFFFE.
Sent: A 0x0090411E (45 ms), 0x19E00006, 0x1B600002; B 0x00800006, 0x0300410E, 0x03800006.

**Solved: the 4.5 s switch is the CAN immobiliser check.** From power-on the ECU counts 0.1 s
ticks (r13-0x4EDF) up to a calibrated limit (0x2D = 4.5 s, byte at 0x5CE451). By then the CEM
must have answered the immobiliser exchange: the 16-bit answer (signal 0x1E0A70) has to equal
the expected value and, in another frame, its complement; each match sets one bit of the flag
byte r13-0x4F34 (0x20, 0x40; P010E500 0x11EF48-0x11EFC0). If not, 0x11F318 re-arms CAN A and B
with the "locked" modes (0xE553C with 0x1E128C / 0x1E11C4): no periodic frames, only the
diagnostic buffers. With the immobiliser coded off (r2-0x596C = 0) the firmware sets both bits
itself (0x11F2D8). The bench now does the same: `enginerun.find_can_immo` finds the flag byte by
that code (all 8 programs: BB00 -0x4F86, C900 -0x4F62, CA10 -0x4FC6, D500 -0x4F2C,
D600 -0x4F90, E300 -0x4F50, E500 -0x4F34, G210 -0x4E99) and holds bits 0x60, like the
immobiliser state byte that was already held at 6. Result with the CAN model on, 9 s run, all 8
programs: A and B keep their 10 receive buffers and periodic frames, no resets, faults at the
end 12 (E500 13); the CEM-configuration path (SFPIDE) clears.

Also fixed in the model: IFLAG is cleared by reading a flag as 1 and then writing 0 to it (the
driver clears buffer k with `sth ~(1 << k)`); the model had it write-1-to-clear, so each clear
wiped every other pending flag and the driver only ever saw its first receive buffer.

How the driver receives (for the next steps): receive objects of 0x1C bytes (+0 RAM copy,
+0xC / +0x17 gate byte and mask, +0x14 type, +0x18 length, +0x19 buffer), listed per mode
(mode +8 list, +0x11 count); polled by 0xE6780. A (network 0x7FDD74, normal mode 0x1E123C):
MB5 0x0100082C -> 0x7FDE00, MB6 0x0110483C -> 0x7FDDD0, MB7 0x01C04026 -> 0x7FDDE0,
MB8 0x02000026 -> 0x7FDDD8, MB9 0x02104136 -> 0x7FDDE8, MB10 0x02804026 -> 0x7FDDF8,
MB11 0x02C00020 -> 0x7FDDF0, MB14 0x1B700030 -> 0x7FDE08. B (0x7FDD50, mode 0x1E119C):
MB3 -> 0x7FDE68 ... MB12 -> 0x7FDE78 (list at 0x1E1734). Signals are read from those copies
through descriptors at 0x1E04xx-0x1E0Exx (+0 byte, +0xC mask, +0xD shift).

**Module frames (`canfeed.py`, `enginerun.py --can feed`).** The layouts come from each
program's own tables: `python canfeed.py --discover` sends one tagged frame into every receive
buffer, finds its RAM copy, then the signal descriptors (+0 signal byte, +4 update-bit byte,
+0xC mask, +0xD shift, +0xE update-bit mask, +0x10 size) that point into it. Output in
`can_rx_layout.json`; all 8 programs are identical (17 ids, 45 described signals on 12 ids).
The key finding: a signal is taken in only while its update bit is set, so zero or constant
frames changed nothing. The frames now carry every update bit, vehicle speed 0 on both sources
(0x02104136 bytes 6-7 and 0x1AA0002A bytes 1-2, read at 0x120814 / 0x1204C8, chosen by
r13-0x5879; the vehicle-speed check is 0x14B234 against the limit at 0x5D429C), wheel speeds 0
(0x01C04026, update bit 0x80 in each high byte), CEM time 0x0010 (0x0100082C bytes 6-7, read at
0x120A6C; 0xFFFF = not available), and 0xAA elsewhere (0xFF in 0x1AA0002A): status/quality bits
no descriptor covers, found by trial (0x00 or 0x55 there sets E500 0x8026E8 / 0x80272C /
0x802782).

Result, 9 s run (250/1200/800/800/800/3000/3000/800/800), faults at the end, `--can quiet`
(TouCAN model, nothing sent) against `--can feed`; no new faults, no resets on any program:

| program | quiet | fed | cleared |
|---|---|---|---|
| P010BB00 | 12 | 9 | 0x80260E 0x802660 0x802662 |
| P010C900 | 12 | 8 | 0x8025DC 0x802630 0x802632 0x802634 |
| P010CA10 | 12 | 8 | 0x8025B4 0x802608 0x80260A 0x80260C |
| P010D500 | 12 | 8 | 0x8025D2 0x802626 0x802628 0x80262A |
| P010D600 | 12 | 8 | 0x8025D2 0x802626 0x802628 0x80262A |
| P010E300 | 12 | 8 | 0x80271E 0x802772 0x802774 0x802776 |
| P010E500 | 13 | 8 | 0x8026E8 0x80272C 0x802780 0x802782 0x802784 |
| P010G210 | 12 | 8 | 0x801EEE 0x801F42 0x801F44 0x801F46 |

Left on every program: the 7 key-on faults that are there without CAN (E500 0x802640 DV-E,
0x802696, 0x8026B0 knock SPI, 0x80270E / 0x802710 / 0x802712, 0x802788), and the "time
information via CAN" fault (E500 0x802730, path 0x9C in 0x14A84C). That one is not the frame:
it is set while B_PWF (r13-0x5876, "condition for powerfail") is set, which the bench always has
because it starts with no kept battery RAM. BB00 has one more, 0x802642, the ADC path 0xBA
(0xCC034), not CAN.

## 3X25T00 (P020G200, S27438 xRom read): UDS on CAN C, no D2

3X25T00 is a P2 program: 11-bit identifiers. A receives 0x070 0x083 0x117 0x127 0x150 0x160 0x1D1 0x1FF 0x20A
0x318 0x335 0x340 0x39B 0x3EE 0x496 0x4A3; B sends 0x030 0x125 0x12A 0x143 0x157 0x167 0x315
0x385 0x392 0x3D3 0x4CA and receives 0x120 0x369 0x3F2; C is diagnostics: requests on 0x7E0
(physical) and 0x7DF (functional), answers on 0x7E8 (ISO 15765 framing). No buffer listens to
0x000FFFFE, so D2 (`AA 50`, `AA 20`, `A6`) gets no answer. This is why its logging file has no
identifier table: diagnostics are ISO 14229 (UDS), not D2. Answers from the emulated ECU:

| request | answer |
|---|---|
| `10 01`, `10 03` | `50 01 ...`, `50 03 00 32 01 F4` (P2 50 ms, P2* 5 s) |
| `22 F1 90` (VIN), `22 F1 8C` (serial) | `62 F1 90 ...`, `62 F1 8C 30 30 30 ...` |
| `27 01` | `67 01` + 3-byte seed |
| `23 24 aaaaaaaa ssss` (ReadMemoryByAddress, 4-byte address, 2-byte size) | `63` + the bytes |
| `2C 02 F3 00 24 aaaaaaaa ssss` (define 0xF300 by memory address; 0x14 and 0x44 formats too) | `6C 02 F3 00` |
| `2C 03 F3 00` (clear) | `6C 03 F3 00` |
| `22 F3 00` (read the defined identifier) | `62 F3 00` + every defined block, in order |

Checked against RAM: 0x7FB000 (4 bytes) + 0x7FF000 (2 bytes) -> `62 F3 00 00 00 00 00 CA FE`,
the bus read 0x00000000 / 0xCAFE. Shorter forms (`23 14 ...` 7 bytes, `23 22 ...`) answer NRC 0x13.
`22 10 64` and `22 00 0C` answer 0x31 (no such identifier), `1A`, `21`, `A5`, `AA` answer 0x11 / 0x7F.

So logging on 3X25T00 is by address, like ME7: define 0xF300 (and up) with `2C 02` from the RAM
addresses of the channels, then poll `22 F3 00`. Antler has no P2 UDS logger today; the
addresses come from this program's own RAM map, not from an identifier table.

**Logging limits and security (15 Dec 2026, `udsbench.py probe`, the ECU's own code).**
- Default session: `2C` and `23` answer `7F xx 7F` (not in this session), `22 F3 00` answers
  `7F 22 31`. After `10 03`, `2C 02` / `2C 03` / `22 F3xx` / `23` (RAM) all work **with no
  security access** (`27` is never needed for them). Flash reads with `23` answer `7F 23 33`.
- At most 30 data bytes per identifier (31 answers `7F 2C 31`), entries of any size up to that;
  identifiers F200-F3FE (F3FF and F400 refused); 60 defined at once; `2C 02` on a defined
  identifier appends. A `22` with up to 10 identifiers is answered in one message; 16 is not.
- The extended session ends after about 5 s without a request, and the definitions go with it.
- Flow control from the ECU is `30 00 0A` (STmin 10 ms), and it sends its own consecutive
  frames one per 10 ms task: a 129-byte answer (4 identifiers) takes about 170 ms.
- A tester sending consecutive frames at exactly STmin can lose one (the ECU polls its one
  receive buffer every 10 ms); `udsbench.py` sends at 1.2 x STmin + 1 ms.
- Identification: `22 F113` / `F191` hardware part (6G9N-12B684-AB), `F120` 6G9N-14C275-AC,
  `F18C` serial, `F180` "5.2C"; `F188` and `F190` are blank on the bench (no EEPROM image).

**Antler's logger, run against the bench** (`Antler\tests\uds_logger_harness.cpp` over
`udsbench.py serve 34600 800`, engine model at 800 rpm): 57 channels of the P020G200 file, 263
records in 30 s, all 14,991 values equal to the RAM the ECU copied when it began each answer,
every answer's data equal to that RAM; 5.9 samples per ECU second (170 ms of ECU time each).
With 12 channels (one identifier): 25 samples per ECU second; Antler's 50 ms pacing gives 20.

**Channel addresses** for P020G200 come from `xport.py`: each P1 instruction that reads or writes
a channel, with 6 instructions before and 4 after, found once in this image; votes pooled over
the 8 P1 programs. 57 of 60 channels carried with all votes agreeing except rlmax_w (8 / 7) and
ub (58 / 62); every address is written by running code with the engine model turning.

## C3: the ME9 virtual cable (built 15 Dec 2026)

`vj2534/server.py --ecu me9 IMAGE --engine --rpm 800 --port 34535 [--tap answers.jsonl]` puts the
ME9 bench behind the ME7 cable's DLL and wire protocol (no new DLL, nothing in the registry).
`run_server_me9.bat IMAGE` starts it; `run_antler_me9.bat` starts the private Antler with
`ME7EMU_PORT=34535`, so its "ME7 Emulator" cable reaches it. An ME7 server on 34534 can run beside it.

- `me9/vcar.py` (`Me9Car`): the bench in the shape `Device` expects of a car. Host frames go to
  every TouCAN module with a buffer armed for the id; frames any module sends go to the host.
  P1 programs get canfeed's module frames and the CAN immobiliser hold. `Tap` records every
  diagnostic answer with the RAM it reports on: at the request (memory reads), at each frame of
  the answer, and for D2 streamed records each 1 ms tick of the 40 ms before (the ECU copies
  the record before it starts sending it: 38 of 11,400 values had changed by the first frame).
- `server.py`: `--ecu me9`; ISO 15765 channels framed by the device (SF / FF / CF, flow control
  `30 00 00` to the ECU, the ECU's own `30 00 0A` honoured at 1.2 x STmin + 1 ms); the virtual
  CEM gives P1 programs a P1 VIN (YV1MW682X72EMU000), so Detect takes the P1 path.
- `vj2534/check_me9_tap.py`: a CSV or read file Antler saved vs the tap, byte for byte.
- Antler private build: `--cabletest <report> detect | log <s> | ram <file> | udsram <file> <start> <size>`
  (Antler/private/CableTest.inc) runs the window's own Detect / Start logging / Read functions
  with no window, against the emulator cable only.

Found on the way, fixed in Antler (1.6.8, no release):
1. **3X25T00 is 11-bit.** Its TouCAN arms only 11-bit buffers (C: 0x7DF / 0x7E0); Antler's P2_UDS
   setting is VIDA's P28 bus, 29-bit (0x18DA10F1). Detect, the logger and the memory read now
   open an 11-bit ISO 15765 channel at 0x7E0 for P2_UDS ECU 0x10
   (common/J2534ChannelProvider.hpp `isMe9P2Uds`). The bench harness had not caught it: it
   handed the logger whole messages, with no identifiers.
2. **3X25T00 memory read form.** UDSReaderMemory sent `23 44 <addr4> <size1>` with no session:
   7F 23 13 here. For this ECU it now sends 10 03 first and `23 24 <addr4> <size2>`, and keeps
   the byte after 63 (it dropped 4 bytes of every 256-byte block). MemoryReaderFactory builds it
   for P2_UDS ECU 0x10. Readable RAM: 7F8000-7F8AFF, 7F8C00-7FD0FF, 7FD200-7FD8FF,
   7FDD00-7FFFFF, 800100-80FFFF (probed per 256 bytes); the rest answers 7F 23 31. Flash 7F 23 33.
3. **ME9 RAM dump stopped at a refused range.** P010E500 answers `BB` at 0x7F8AA8 with 7F BB 33
   (a protected range); the dump counted refusals as lost answers and stopped after 16. A
   refused chunk is now saved as 00 and counted; only unanswered chunks stop the dump.
4. **ME9 stream stop.** P010E500 counts streams: every `A6 F0 00 04` it accepts while streaming
   starts one more, and each `A6 F0 00 00` ends one (the answer, `E6 F0 00`, comes either way).
   After Antler's 5 s repeats (the 5th is refused, 7F A6 10) one stop left it streaming; with
   no D2 request it ends about 10 s later, but the next session's reads kept it going and the
   64 KB RAM read took 24 min with every request asked twice. Antler now sends the stop until
   no record follows within 400 ms (7 times after a 30 s log), logged as "Stream stop sent N
   times". Shown on the wire: 1 start + 4 accepted repeats needed 5 stops.

Results (private Antler over the cable, engine at 800 rpm, 15 Dec 2026):

| | 3X25T00 (P020G200) | P010E500 (31286244) |
|---|---|---|
| Detect | P2_UDS, ECU 10, P020G200, file P020G200 (57 ch.), 5.7 s | P1, ECU 7A, P010E500, file 31286244 (60 ch.), 0.1 s |
| Log, 30 s | 176 rows, 5.9 samples/s (asked per sample) | 187 rows, 6.2 samples/s (streamed) |
| Log values vs answers | 10,032 of 10,032 equal, in order | 11,220 of 11,220 equal, in order |
| Answers vs ECU RAM | 10,089 of 10,089 values | 11,340 of 11,340 values (within the 40 ms span) |
| RAM read (Read screen) | 16 KB 7F9000-7FCFFF (64 x `23` of 256 B), 24.4 s: file = answers, answers = RAM (1 of 64 only within the span) | 64 KB 7F8000-807FFF (8,192 x `BB` of 8 B), 251 s: file = answers; 120 chunks refused (7F BB 33, 960 B in 4 ranges) saved as 00; 8,039 of 8,072 answers equal RAM at a 1 ms tick between request and answer; 33 hold values that lasted under 1 ms (stack 7FFCxx, task flags) |

Flash is not readable this way on either ECU (7F 23 33 / 7F BB 33 / 31): a flash read needs the
bootloader, which the bench does not model. Nothing here has been tried on a car.

## 3X25T00 (P020G200): receive tables, module frames, air and boost (16 Dec 2026)

**Receive tables** (`canrx.py IMAGE P020G200 --json can_rx_layout_p2.json`; nothing held during
discovery): the P2 driver is the P1 driver with 11-bit identifiers. Every receive buffer has a RAM
copy (A 0x7FDDFC-0x7FDE74, B 0x7FDE7C-0x7FDE8C, C 0x7FDEEC-0x7FDF24) and 88 signal descriptors with
update bits point into them (+0 signal byte, +4 update byte, +0xC mask, +0xD shift, +0xE update
mask, +0x10 size, as P1), read through the getters 0x349B4 / 0x349C4 / 0x349E0 / 0x34630:

| bus | ids (signals) |
|---|---|
| A | 0x70 (3) 0x83 (9) 0x117 (5) 0x127 (1) 0x150 (5) 0x160 (5) 0x1D1 (4) 0x1FF (6) 0x20A (4) 0x318 (5) 0x335 (1) 0x340 (2) 0x39B (4) 0x3EE (4) 0x496 (6) 0x4A3 (3) |
| B | 0x120 (1) 0x369 (1) 0x3F2 (0) |
| C | 0x94 (1) 0x105 (1) 0x148 (1) 0x149 (2) 0x2FA (4) 0x400 (0) 0x405 (0) 0x471 (1); 0x631 armed, no copy found |

**Module frames** (`p2can.py`, `enginerun.py --can feed`, `vcar.Me9Car`): every id every 20 ms,
0x00 with every update bit set. **0x70 is not sent**: it is the only frame that moves the
program's immobiliser state machine (state byte r13-0x279E, code 0xFAB80-0xFCF68). Fed alone on a
bench with nothing held, the state goes straight to 10 and the variables r13-0x4A2C..-0x4A29 and
r13+0x44A9..+0x44B0 change; feeding each of the other 26 frames alone changes none of them.
0xAA as the filler (canfeed's P1 choice) sets 4 paths through the contents of 0x1FF (0x802974),
0x340 (0x802980, 0x8029B6) and 0x471 (0x8029FC); 0x00 sets none.

No fault path on this program depends on a frame being there within the run: quiet (TouCAN model,
nothing sent) and fed both end with the same paths, and leaving out any one frame changes nothing
(9 s profile). So the frames do not shorten the list; what did:

| bench | fault paths at the end (250/1200/800/800/800/3000/3000/800/800) |
|---|---|
| before (no air model, pedal at the 2.5 V default) | 12 |
| + air model (HFM follows the throttle) | 11 (0x802A8A cleared) |
| + its analog pedal released (0x10 = 0.75 V, 0x17 = 0.375 V) | **5**: 0x8029B4 0x802A40 0x802A4E 0x802AAA 0x802AAE |
| + p2can frames | 5 (no change) |

(P1 bench: 8 with the CAN feed.) The pedal: P020G200 reads it as two analog sensors, sensor 1 on
QADC logical channel 0x10 (word 0x7FB2CA follows it exactly, 1024 per 5 V), sensor 2 on 0x17, which
the P1 programs use for the battery; at the 2.5 V default both read half pressed and implausible
(paths 0x80293C 0x802A4A 0x802A9E 0x802AA0 0x802AA2 0x802AA8). Found by sweeping every channel
with the engine profile (24 runs at once). Moving the pedal with sensor 2 = half of sensor 1 sets
0x802A9E / 0x802AA4, so the pedal stays released on this program for now: the sensor-2 relation
off idle is open, and with it the boost demonstration (no load request, ldtvm stays 0).

**Air and boost**: `air.AirPath` / `air.Boost` now run on P020G200 at its own addresses, xport.py's
votes from the 8 P1 programs (`me9/xport/P020G200.csv`, read through `chanmap.py`): msdk_w
0x7FAE32, fkmsdk_w 0x7FACD6, mshfm_w 0x7FBC62, pvdkds_w 0x7FB592, ldtvm 0x80433E, nmot_w 0x7FB79E,
MSHFMU at r2-0x624E. mshfm_w follows msdk_w (377 / 372 at 800 rpm, 545 / 568 at 4000), pvdk reads
1010-1021 hPa against plsol 1009.

### P020G200 pedal and battery, corrected (16 Dec 2026, evening)

**Channel 0x17 is the battery on this program too**, not pedal sensor 2: 0xAA3D8 scales it like
the P1 programs (raw x 0x3C5 / 16) into ub (0x7FABE9, 0.0942 V/bit): 0.375 V read 1.8 V, 2.92 V
reads 14.0 V. At 1.8 V the pedal module (and other checks) do not run (battery condition
r13-0x5405 > cal 0x1D4B14), so the "5 paths" in the table above came from a flat battery, not
from a released pedal. enginerun now leaves 0x17 at 2.92 V on P020G200 too.

**The pedal is the P1 arrangement:** sensor 1 is the PWM input (0x11EA70: 0x2CA38 channel 0,
high time x1024 / period -> r13-0x4712), sensor 2 comes over CAN in 0x117 (bytes 2-3, 10 bits,
descriptor 0x1E0658, update bit byte 4 bit 6; -> r13-0x4A0C -> -0x4A12 -> -0x470A). Both are
read only while the key/power state in 0x160 byte 5 bits 2-6 (r13-0x4B99, descriptor 0x1E0DC4)
is 6..9; with the 0x00 filler it was 0 and both sensors read 0. The two must agree
(|s1 - s2| <= cal r2-0x1EA8, 0xAAE24); a mismatch latches r13-0x535E bit 7 (0xAB294) and holds
wped_w at 0 until power-off. p2can.py now sends key state 7 and, with enginerun's pedal on (the
default), 0x117 with the PWM duty. Fed this way the immobiliser variables do not change
(r13-0x279E 6, -0x4A2C 8, -0x4A29 0xAC, +0x44A9 3, as without it); 0x70 is still not sent.

| bench (P020G200, CAN feed) | wped_w |
|---|---|
| pedal 10 % (released) | 0 |
| 30 % | 23798 (36.3 %) |
| 60 % | 60513 (92.3 %) |

Same as P1 (P010E500: 30 % -> 36 %, 60 % -> 92 %). Fault paths at the end of the default profile
(250/1200/800/800/800/3000/3000/800/800): 16 (0x802906 0x80293C 0x802956 0x802958 0x80298C
0x80298E 0x8029B4 0x802A26 0x802A40 0x802A4A 0x802A4E 0x802A9E 0x802AA0 0x802AA2 0x802AA8
0x802AAE); with the pedal at 30/60 % at 800 rpm for 7 s: 7.

**Stopped: the receive buffers are torn down at 4.57 s: the CAN immobiliser check.** From
4.57 s, whatever the rpm, pedal or key state, the program re-arms CAN A at 0x356B4 / 0x357BC
(every buffer cleared, then only buffer 0 armed, for 0x160; B none; C 0x400 0x405 0x7DF 0x7E0) and
every other frame is dropped, so sensor 2 freezes and a later pedal move latches the mismatch.
The time and the result are those of the P1 programs' 4.5 s CAN immobiliser check (above), and
enginerun.find_can_immo finds no P1-style flag here. Lifting it would need 0x70 / the CEM's
immobiliser answer or a held immobiliser state, which this bench does not do (no immobiliser
overrides; the P1 hold is not extended to P020G200). So the P2 bench takes CAN for 4.5 s only.
Boost demonstration on P020G200: not done; within 4.5 s of power-on (crank at 1 s) the engine
has no load request (ldtvm 0 at 800 rpm) and the turbo model cannot spool, so it would show
nothing. The pedal result above is inside that window.

## PS50F100 (Ford Focus RS): see ME9_programs.md

Ford layer, 11-bit, no update bits, length-checked receive buffers; `fordcan.py` feeds 8 of its 9
receive frames (0x46, a request/answer exchange that may be PATS, is not sent): 16 -> 12 paths.
