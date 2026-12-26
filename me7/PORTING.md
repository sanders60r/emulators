# Virtual car on every ME7 software (`car/addrs.py`, `car/addrport.py`, `car/survey.py`)

The virtual car was built on 50GPHJ and used about 25 of its RAM addresses, plus some calibration
addresses and flag bits. They are now looked up for each software, so the same car runs on any ME7
file in the archive.

## How the addresses are found

1. **The software's own PID table** (logging library `<SW>_PID_RAM.csv`), where the variable has a
   VIDA / A2L name: TMOT, NMOT_W, RL_W, FR_W, LAMSONI_W, B_ECULOCK and the rest. This is taken as
   ground truth. The software name comes from the ident block (`50GPHJ.a2l`), as Antler reads it.
2. **The code that uses it** (`addrport.Porter`) for everything else: cam solenoid duty,
   vehicle-configuration block, monitoring-ASIC question, coolant range bit, knock gain,
   calibration (boost-sensor gain and offset, coolant curves).
   - Every instruction in 50GPHJ that has the address as an operand is found. The forms are a DPP2
     page offset, `EXTP #page`, an internal-RAM / SFR address, a bitoff byte, DPP0 / DPP1 for
     calibration, or an offset with a `MOV Rn, #page` register.
   - The same instruction is found in the target by the 24 bytes around it, with the operand
     masked.
   - The target's operand is decoded back to an address. Every site votes, and a result counts
     only if at least 60 % of the sites agree.
   - Bit flags (`port_bit`) are matched through their BSET / BCLR / JB / JNB instructions, so the
     target's bit number comes along with the word. On 50GSHJ, for example, the throttle-test flags
     are FD6C.12 / FD68.10 instead of .5 / .3.
3. **The code alignment** (`car/alignport.py`) for what the byte window misses where the code
   around a variable changed (mostly the -2004 builds and the 20 / 10 / 1x / 0x / 30-series):
   - the variables named in both PID tables (about 300) are anchors; where an anchor is used in
     each code gives candidate offsets, and a reference place keeps the offset its neighbours
     (within 96 bytes) agree on: an alignment point;
   - every RAM and internal-RAM operand of the reference code is mapped through the nearest
     point; the same two opcode bytes at exactly that spot in the target make a vote;
   - variables with 2+ agreeing votes become anchors and the alignment is built again
     (40LRHJ: 1000 -> 23000 points, 550 -> 2900 variables in 9 rounds);
   - it is graded on each software: 20 % of the shared PID names are held back, and the
     alignment is used only if it puts at least 90 % of those it finds on the right address
     (40LRHJ 95 %, 20NCHJ 97 %, 20FWHJ 90 %).
4. **The second analog bank** (`addrs.bank_base`). Boost pressure, ambient pressure, the pedal
   monitoring copy, E-box temperature and the cam solenoid feedback arrive in a block of ADC
   words that one function unpacks as a run of `MOV Rn, mem` with the address rising by 2. That
   run gives the base directly: 0xF52E (15 words) on 50GPHJ, **0xF52C on 50GSHJ, 0xF526 on
   40GPHJ, 0xF538 on 60GPHJ**, and in external RAM on the older builds (0x300212 / 14 words on
   40LRHJ, 0x300228 / 16 on 20FWHJ). The car fed 0xF52E on every build before, so the 2005+
   builds read their pressure sensors from the wrong words; that was their SFPDSL / SFPPVDE /
   SFPPVDR / SFPTUM / SFPUFSGA / SFPUFSKA.
   In external RAM the words are written, not held: the ECU's start-up RAM test (0x80382 ->
   0xB6B9C on 40LRHJ) writes and reads back every cell of 0x300000-0x31FFFE, and a held word
   fails it (SRST at 0xB6C16). Nothing else writes that buffer while running.
5. **Not found:** the address is set to None, and the car leaves that piece out (no lambda servo, no
   VVT, throttle blade held, and so on) rather than writing to a wrong address.

Cam solenoid duty no longer needs an address: it is read from the on-chip PWM module
(channel 0 intake, channel 1 exhaust, duty = PW / (PP + 1), period 1250), the same on 50GPHJ and
40LRHJ (`Car.cam_duty`). The RAM duty word is only the fallback.

Checked against the PID tables: 21 of 22 named variables land on the same address on 50GSHJ and on
40GPHJ. The odd one, PVDKDS_W, is where the code clearly uses F464 and the table lists F462.
Porting one software takes about 5 s; results are cached in `car/addrcache/`.

## Survey of the archive (26 Nov, late), `python car/survey.py`

Key on, throttle test, crank, idle at 900 rpm, then pedal 60 % at 4000 rpm. "rl" is the load at
that point (87 % on a healthy 50GPHJ; ~20 % means the throttle is in limp mode). "Fault paths
set" lists SFP words other than 0x2002 / 0x2000 / 0, read from that software's own PID table.

| Software | Flash | CPU | Resets | Not found (of 50) | rl at 4000 | Fault paths set |
|---|---|---|---|---|---|---|
| 50GPHJ | 1024 kB | 40 MHz | - | 0 | 87.4 | 0  |
| 50GSHJ | 1024 kB | 40 MHz | - | 2 | 20.2 | 4 SFPDVEF SFPDVEL SFPDVER SFPDVEUB |
| 50GMHJ | 1024 kB | 40 MHz | - | 0 | 87.4 | 0  |
| 50GRHJ | 1024 kB | 40 MHz | - | 0 | 119.3 | 0  |
| 50QGHJ | 1024 kB | 40 MHz | - | 14 | 23.5 | 4 SFPDSL SFPDSVLU SFPSF2T SFPTM |
| 50QFHJ | 1024 kB | 40 MHz | - | 13 | 30.2 | 3 SFPDSVLU SFPSF2T SFPTM |
| 50WRHJ-Z6 | 1024 kB | 40 MHz | - | 4 | 121.1 | 0  |
| 40GMHJ | 1024 kB | 40 MHz | - | 0 | 19.4 | 4 SFPDVEF SFPDVEL SFPDVER SFPDVEUB |
| 40LLHJ | 1024 kB | 40 MHz | - | 15 | 21.8 | 4 SFPBREMS SFPDSL SFPDSVLU SFPSF2T |
| 40GPHJ | 1024 kB | 40 MHz | - | 0 | 23.7 | 4 SFPDVEF SFPDVEL SFPDVER SFPDVEUB |
| 40GSHJ | 1024 kB | 40 MHz | - | 2 | 19.4 | 4 SFPDVEF SFPDVEL SFPDVER SFPDVEUB |
| 40LPHJ | 1024 kB | 40 MHz | - | 15 | 14.7 | 3 SFPBREMS SFPSF2T SFPTM |
| 40LRHJ | 1024 kB | 40 MHz | - | 15 | 25.8 | 3 SFPBREMS SFPDSVLU SFPSF2T |
| 40LNHJ | 1024 kB | 40 MHz | - | 15 | 18.7 | 3 SFPBREMS SFPDSVLU SFPSF2T |
| 40LISC | 1024 kB | 40 MHz | - | 17 | 18.8 | 3 SFPBREMS SFPDSVLU SFPSF2T |
| 40LKMA | 1024 kB | 40 MHz | - | 14 | 18.8 | 3 SFPBREMS SFPDSVLU SFPSF2T |
| 20FWHJ | 1024 kB | 24 MHz | - | 23 | 9.9 | 7 SFPBREMS SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 20FMFP | 1024 kB | 24 MHz | - | 23 | 10.5 | 9 SFPAP12T SFPBREMS SFPDK SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA |
| 20FKTH | 1024 kB | 24 MHz | - | 20 | 6.8 | 9 SFPAP12T SFPBREMS SFPDK SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA |
| 20FVHJ | 1024 kB | 24 MHz | - | 21 | 8.0 | 7 SFPBREMS SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 20FEMH | 1024 kB | 40 MHz | - | 20 | nan | 6 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPSF5T SFPTM |
| 20NHHJ | 1024 kB | 40 MHz | - | 15 | 2.0 | 6 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPTA SFPTM |
| 20NCHJ | 1024 kB | 40 MHz | - | 14 | 23.6 | 5 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPTA |
| 20NKHJ | 1024 kB | 40 MHz | - | 17 | 23.6 | 5 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPTA |
| 20KPSC | 1024 kB | 40 MHz | - | 16 | 1.7 | 4 SFPBREMS SFPDSL SFPDSVLU SFPSF2T |
| 20KTHJ | 1024 kB | 40 MHz | - | 17 | 1.7 | 4 SFPBREMS SFPDSL SFPDSVLU SFPSF2T |
| 20KSHJ | 1024 kB | 40 MHz | - | 16 | 24.3 | 5 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPTM |
| 20FQMA | 1024 kB | 24 MHz | - | 20 | 10.5 | 9 SFPAP12T SFPBREMS SFPDK SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA |
| 20NDMA | 1024 kB | 40 MHz | - | 14 | 1.0 | 6 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPTA SFPTM |
| 20NGHJ | 1024 kB | 40 MHz | - | 15 | 15.4 | 4 SFPBREMS SFPDSVLU SFPSF2T SFPTA |
| 20L0MH | 512 kB | 24 MHz | - | 29 | 2.7 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 20R1HJ | 512 kB | 24 MHz | - | 25 | 12.4 | 8 SFPBREMS SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 20N0MH | | | error (incomplete read) | | | |
| 10ERHJ | 1024 kB | 24 MHz | - | 21 | 10.2 | 9 SFPBREMS SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 10EVHJ | 1024 kB | 24 MHz | - | 20 | 10.3 | 9 SFPBREMS SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 10J0MG | 512 kB | 24 MHz | - | 30 | 2.7 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10MMHJ | 1024 kB | 40 MHz | - | 19 | 24.0 | 5 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPWFS |
| 10ENFP | 1024 kB | 24 MHz | - | 19 | 10.5 | 11 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10EPFP | 1024 kB | 24 MHz | - | 19 | 10.1 | 11 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10EQHJ | 1024 kB | 24 MHz | - | 22 | 9.8 | 11 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10L0MH | 512 kB | 24 MHz | - | 29 | 3.4 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10N0MH | 512 kB | 24 MHz | - | 30 | 2.7 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 10MQHJ | 1024 kB | 40 MHz | - | 17 | 24.0 | 5 SFPBREMS SFPDSL SFPDSVLU SFPSF2T SFPWFS |
| 10R1HJ | 512 kB | 24 MHz | - | 23 | 10.1 | 9 SFPBREMS SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 1XEBMH | 1024 kB | 24 MHz | - | 25 | 2.3 | 10 SFPAP12T SFPBREMS SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE SFPTA |
| 1XEIMH | 1024 kB | 24 MHz | - | 21 | 10.2 | 11 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 1XEKMH | 1024 kB | 24 MHz | - | 21 | 10.1 | 11 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 00ENFP | 1024 kB | 24 MHz | - | 25 | 9.3 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 00EPFP | 1024 kB | 24 MHz | - | 25 | 9.3 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 00EVHJ | 1024 kB | 24 MHz | - | 25 | 9.3 | 7 SFPBREMS SFPDSL SFPDSVLU SFPKPE SFPNWE SFPTA SFPVFZ |
| 0XEKMH | 1024 kB | 24 MHz | - | 24 | 9.3 | 10 SFPAP12T SFPBREMS SFPDK SFPDSL SFPDSVLU SFPIDE SFPKPE SFPNWE |
| 30EUHJ | 1024 kB | 24 MHz | - | 26 | 8.4 | 6 SFPBREMS SFPIDE SFPKPE SFPNWE SFPTA SFPVFZ |
| 30NESC | 1024 kB | 40 MHz | - | 19 | 17.6 | 4 SFPBREMS SFPSF2T SFPTA SFPTM |
| 60GPHJ | 1024 kB | 40 MHz | - | 2 | 16.6 | 4 SFPDVEL SFPDVEUW SFPICLSU2 SFPLSV2 |
| 60GSHJ | 1024 kB | 40 MHz | - | 2 | 16.6 | 6 SFPDVEF SFPDVEL SFPDVER SFPDVEUB SFPICLSU2 SFPLSV2 |
| 60LPHJ | 1024 kB | 40 MHz | - | 16 | 17.1 | 4 SFPBREMS SFPDSL SFPDSVLU SFPSF2T |
| 60LRHJ | 1024 kB | 40 MHz | - | 15 | 17.2 | 4 SFPBREMS SFPDSL SFPDSVLU SFPSF2T |

**What this shows:**
- **No resets anywhere** (20N0MH is an incomplete read).
- **Fault-free like 50GPHJ:** 50GMHJ, 50GRHJ, 50WRHJ-Z6.
- **The other 2005+ builds** (50GSHJ, 40GMHJ / 40GPHJ / 40GSHJ, 60GPHJ / 60GSHJ) are down to the
  key-on throttle self-test (SFPDVEF / DVEL / DVER / DVEUB), which leaves the throttle in limp
  mode. Their test drives the motor duty directly (F43E, direction FD68.10 on 50GSHJ) instead of
  moving the position setpoint, so the servo model of the blade does not answer it, and a plain
  motor-and-spring model did not pass it either. The 60G* builds also want a second CJ125
  (SFPICLSU2 / SFPLSV2).
- **The -2004 builds and the 20 / 10 / 1x / 0x / 30-series** run with 3-11 fault paths, almost
  all from CAN: SFPBREMS (brake), SFPIDE (CEM identifier check), SFPVFZ (speed), SFPKPE, SFPNWE,
  SFPSF2T. They listen for a different frame set (40LRHJ: ABS 0x00A24026, CEM 0x0242C07C;
  20FWHJ: everything on CAN1), and the virtual car only sends the 50GPHJ frames. The project's
  "Volvo ME7.0.1 CAN.pdf" (Bosch N3T function sheet, 2003) lists that generation's frames.

## Update (26 Nov, night): 16 softwares fault-free

- **Throttle: motor model from the H-bridge pins** (`Throttle.MODE = 'motor'`, now the default).
  Duty = PWM channel 2 (PW2 / (PP2 + 1)), direction P7.2 = open / P7.7 = close, P2.11 = bridge
  off: the same on every build. Second order (motor + blade time constant 15 ms, return spring,
  limp-home preload), stepped every 2500 instructions. The 2005+ key-on test drives the duty
  directly, which the old setpoint-follower could not answer; a first-order model chattered
  against the ECU's controller. 50GPHJ is unchanged (clean pull, flash and cable tests).
- **Second CJ125 on P3.7** for the 60G* builds (SFPICLSU2 / SFPLSV2).
- **CAN frames per generation** (`CanFrames`): the car reads which IDs the ECU's receive
  objects listen for. 2005+ (0x00E24026): the 50GPHJ set. 2003-2004 N3T (0x00A24026): BCM speed
  and brake, CEM cruise buttons, key position, global parameters (SignalConfigID, outdoor temp),
  fuel / transponder, from the Bosch ME7.0.1 N3T CAN list in the project. nodeconfID is read from
  each flash (`nodeconf_id`): 0x010A on the 2005+ builds, 0x0107 on 40LRHJ / 20NCHJ, 0x0103 on
  10MMHJ / 20FWHJ.
- **Boost sensor on the -2004 builds** (`addrs.pvdk_conv_old`): ((raw << 5) x gain >> 14) +
  offset in 0.0390625 mbar (40LRHJ gain 0x170B2, offset 0x170B4; 1013 mbar = raw ~390).
- `faults.py` skips PID entries outside the build's fault-path block (40LRHJ "SFPSF2T" at
  0x301042 is not a fault-path word).

Fault-free now: 50GPHJ, 50GSHJ, 50GMHJ, 50GRHJ, 50WRHJ-Z6, 40GMHJ, 40GPHJ, 40GSHJ, 40LRHJ,
40LNHJ, 40LISC, 40LKMA, 60GPHJ, 60GSHJ, 60LPHJ, 60LRHJ. One path left: 20NCHJ, 20NKHJ (SFPTA),
40LLHJ (SFPDSVLU). The 1999-2002 builds (20F*, 10E*, 1X*, 0X*, 00*, 30EUHJ, the 512 kB files)
use a third, single-bus frame set (0x0020003A, 0x00C00024, 0x00D0007C ...) with no spec in the
project; it has to come from their Volcano tables.

## 1999-2002 frame set (26 Nov, late)

No signal list for these in the project, so the layout comes from the ECU's own Volcano receive
descriptors in page 4: type 0x15 (with update bit) / 0x11, bit offset, top pad, bytes, last byte in
the frame buffer, update mask, update byte, frame-received flag. The frame buffer of each CAN ID
was found by sending marker frames. Decoded this way, 40LRHJ's frames match the Bosch N3T list
bit for bit, and 20FWHJ's map onto the same signals: 0x00300036 = ABS (speed b0-15, update
b56), 0x0050003C = CEM key position, 0x00C00024 = cruise buttons (update b5, sequence b8-10,
check b16-20), 0x0100002A = fuel / transponder, 0x00D0007C = CEM global parameters
(`CanFrames.step_early`).

Fixed on the way: the two global-parameter blocks were sent in the same step, so block 2
overwrote block 1 in the ECU's receive object before the firmware read it (SFPIDE). They now go
in separate steps (both older frame sets).

20FWHJ now passes the speed and ID checks. It still has SFPBREMS, SFPKPE, SFPNWE, SFPTA, and its
throttle stays shut: at key-on the ECU never starts the throttle self-test (duty stays 20,
PWM2 idle), so something earlier holds its throttle control off. That is the next thing for
the 24 MHz builds.

## Slow fault codes on 40LRHJ, and the survey after (26 Nov, 23:00)

Antler read five codes from 40LRHJ after a few minutes of idling. All five were bench gaps, and
40LRHJ now idles 4 minutes with no fault path set:
- **530B MIL request line (SFPMFB):** automatic builds listen for the gearbox. The N3T frame set
  now includes TCM_HS_02 (0x0080402A: torque control 0x1FF = none, gear, lever D, QFs) and
  TCM_HS_03 (0x02A00022: oil 85 C, MIL request 0), from the Bosch N3T list.
- **2810 O2 heater (SFPHSV):** the heater runs in software (40LRHJ state bit FD2C.9), and the
  diagnosis (0x8CDD0) compares the feedback UHSV (bank word 12 >> 2) with that bit: off and
  mid-scale = open circuit. `addrs.heaters` finds the word and the state bit per build from the
  code (40LNHJ FD2C.8, 60LRHJ front and rear, 50QGHJ, and word 2 on the 1999-2002 builds);
  `Car.feed_heaters` writes battery level (920) while off and low (20) while on.
- **2000 coolant (SFPTM):** 40LRHJ linearises coolant with eight byte curves, raw >> 8 picking one
  of four per range, range bit FD50.14 picking cold or hot (0x88DF6). `addrs.coolant_curves` finds
  them from the code that writes TMOTLIN (also 40LNHJ, 20NCHJ, 60LRHJ, 10MMHJ), and
  `coolant_inverse` sends the exact raw for 90 C in the selected range. A servo on TMOT or TMOTLIN
  did not work: TMOT turns into a substitute value, and the range switch makes TMOTLIN jump.
- **913C throttle adaptation / SFPLLR idle control:** the bench held 900 rpm while the ECU asked
  for its own idle speed. `Engine.idle` now moves rpm toward NSOL (x10 rpm, from the PID table)
  while the pedal is released; warm 40LRHJ settles at about 680 rpm. The server keys use it too.
- **Overboost (SFPLDO):** the bench turbo is sized per software: max boost = the filtered boost
  request (~0.5 s, after 1 s of pedal; 40LRHJ's request spikes to 0xFFFF after start and to
  ~1.25 bar for a moment at tip-in) / 0.65, at most 1.4 bar. 40LRHJ gets 1.11; 50GPHJ keeps 1.4.

Survey after this: the same 16 softwares fault-free; one path left on 40LLHJ, 40LPHJ, 50QFHJ
(SFPDSVLU) and 20NCHJ, 20NKHJ, 30NESC (SFPTA). 50GPHJ unchanged (pull, flash, cable).

## Boost sensor on the older builds, and stored-fault counting (26 Nov, 23:55)

- **40LLHJ / 40LPHJ (SFPDSVLU):** the boost sensor read 1265 / 760 mbar at key-on. Cause: the
  bench's 5120 scale (pscale) used a PVDE word that is only reliable where the 2005+ conversion
  was found; on the -2004 builds it was ported to a wrong word. pscale now stays 1 there.
- **50QFHJ / 50QGHJ:** their boost conversion was not found (other registers). `pvdk_conv_old`
  now matches the form in any registers, ties the raw operand to bank word 10's unpacked copy
  (`unpack_dest`), and uses >> 14 everywhere.
- **Self-check (`Car.check_boost`):** on builds with the -2004 conversion the bench compares the
  ECU's own PVDKDS_W with the model pressure every ~75 ms and corrects a scale factor (pfix) when
  they differ by 2-20 %; larger differences are left alone (a reading the ECU froze after
  flagging the sensor must not be chased).
- **Fault counting:** a fault path counts as faulty only when status bit 12 (fault stored) is
  set (`faults.stored`). 0x2002 = tested, no fault; 0x0100 / 0x0140 / 0x0840 / 0x2101 are tests
  not finished, shown by Antler as "not present, test not completed". `survey.py` lists them as
  pending.

**Survey: 25 of 56 softwares with no fault stored** - all 2005+ builds (50G*, 50WRHJ-Z6, 40G*,
60G*), all 2003-2004 N3T builds (40L*, 60L*), 50QFHJ, and 20NCHJ / 20NDMA / 20NGHJ / 20NHHJ /
20NKHJ / 30NESC (intake-temp test pending only). Left:
- 50QGHJ: SFPDSL.
- 20KPSC / 20KSHJ / 20KTHJ / 20FEMH and 10MMHJ / 10MQHJ: SFPBREMS + SFPSF5T (+ SFPWFS). The 20K
  builds use a fourth frame set (0x0012C024, 0x00D28026, 0x0102C02C ...) that the bench does not
  send yet; by signal layout their 0x0012C024 matches the N3T brake frame 10 of 11 signals. Next:
  an automatic signal-by-signal transfer from the N3T frames.
- The 1999-2002 builds: throttle self-test never starts (open), plus CAN items.

## Next

1. Why the 1999-2002 builds never start the throttle self-test (20FWHJ).
2. The single paths left (SFPTA on 20NCHJ / 20NKHJ, SFPDSVLU on 40LLHJ, SFPDSL / SFPTM on 50QGHJ / 50QFHJ).
3. The flash test and Antler cable test on each software that runs clean.

## CAN frame transfer, range-checked bank words, toggled update bits (27 Nov, 00:30)

**29 of 56 softwares now run with no fault stored** (was 25): 20KPSC, 20KSHJ, 20KTHJ and 20FEMH
are clean, and 10MMHJ / 10MQHJ are down to SFPWFS alone.

- **`car/canmap.py`: frame layouts read from the ECU.** Every receive signal has a Volcano
  descriptor in page 4; a throw-away boot sends each listened-for ID a marker frame to learn which
  RAM buffer is which frame (~2 s, cached as `addrcache/<md5>_can.json`). A frame set the bench
  has no list for (the 20K*/20FEMH set: brake 0x0012C024, speed 0x00D28026, key 0x0102C02C,
  fuel 0x01200028, gearbox 0x01900022, cruise 0x00608024) is matched to the N3T or 1999-2002
  frame with the most signals in common, and filled signal by signal: common signals take the
  known frame's value, 2-bit quality flags 01, everything else 0, every update bit set.
  `CanFrames.step_mapped` does this for gen 'other' and 'P2-early'; the 2005+ and N3T paths are
  unchanged. Frames that match nothing well (20K 0x0042C02A / 0x00A2002E) are not sent.
- **Range-checked second-bank words** (`addrs.bank_ranges`, key `BANK_RANGES`, cache `_v` 11).
  10MMHJ word 2 (0x3FE1C -> [8C12] -> byte [86D9]) is checked 23..213 (raw/4) at 0x32D40; the
  50GPHJ default of 1023 there stored SFPBREMS at key-on. The bench now feeds mid-range for any
  word with such a check (found by MOV/SHR #2/MOVB, then CMPB lo + JMPR cc_NC, CMPB hi +
  JMPR cc_ULE). Only 10MMHJ / 10MQHJ have it.
- **Update bits toggle on the 1999-2002 builds.** 10MMHJ takes a signal as new when its update
  bit changes: vehicle speed (handle 0x43A -> 0x90F4.7 -> 0x8F34.9) never counted as received
  with the bit held at 1, and SFPSF5T stored after ~6 s. Early-build frames now send each update
  bit 1, 0, 1, 0 (per frame). No change on any other early build.
- **SFPWFS (10MMHJ, 10MQHJ, several 1999-2001 builds) is left as is.** It is the immobilizer
  challenge/response with the CEM (state machine at 0x82600, timeout -> code 4 -> path 0xA2).
  The bench does not answer immobilizer challenges, on purpose; the engine runs without it.

Still open on the 1999-2002 builds: SFPBREMS on the rest (a different check from 10MMHJ's),
the throttle self-test (SFPDSVLU / SFPKPE / SFPNWE), SFPAP12T / SFPDK / SFPDSL on some.
50QGHJ SFPDSL. 20N0MH stops with an address error (most addresses not found).

## Scope: the ME7.0.1 builds, all clean (27 Nov, 12:45)

Alex: the 20-50 ME7.0.1 builds are what matters; the 24 MHz builds (20F*, 20L0MH, 20R1HJ,
30EUHJ, and the 10 / 1X / 0X / 00 series) are ME7.0 with a different throttle body, skipped.

**All 30 builds in scope run the drive with no fault stored:** 20FEMH, 20K* (4), 20N* (5),
30NESC, 40G* / 40L* (10), 50G* / 50Q* / 50WRHJ-Z6 (7), 60G* / 60L* (4) - by survey.
20N0MH is left out: its only file is in the archive's "incomplete or odd-size reads" folder.

- **50QGHJ SFPDSL:** the boost self-check (`Car.check_boost`) read a ported word that sat at
  982 mbar whatever the bench fed, so it kept raising pfix (to 2.4) and the ECU saw 1519 mbar
  at start. The check now stops for good when its reading did not move after a correction.
- **Flash test on every family** (`car/flashtest.py`, Antler's frames, both bootloaders):
  20NCHJ, 20KSHJ, 20FEMH, 30NESC, 40GPHJ, 50QGHJ, 60LRHJ, 50GPHJ all FLASH OK, ~20 s each.
  The wake-up check counted only frame 0x0062401E; it now counts any ID the application sent
  before the flash (20KSHJ / 20FEMH use the fourth frame set).

## Gearbox frames for the automatics, and the survey again (15 Dec)

The 26 Nov table above is history: the throttle limp it shows (rl ~20 on 40LRHJ, 40GPHJ ...) was
fixed by the motor throttle model and the per-generation CAN frames. On 40LRHJ and 40GPHJ the
key-on test finishes (FD72.14 / FD6C.5, at the same point as 50GPHJ), the throttle opens fully
(WDKS 254, WDKBA 254-255) and no fault path is set. 40LRHJ's rl 70 is boost still building in
the measuring window (its bench turbo is capped at 1.11 bar).

Four builds in scope ran with no fault stored but at part throttle: all automatics (B_AUTGET,
FD00.4) on a frame set that the bench sent no usable gearbox frame for.
- **60GPHJ / 60GSHJ (2005+ set):** no gearbox frame, so GEAR_TCM / GANGAUTI = 0. The ECU then
  limits engine speed (B_NMAX, FD22.4, on at 4000 rpm) and cuts torque (MIFA 52000 -> MISOLV
  11700): throttle ~19 %, rl 29. Forcing the gear to 3 in a scratch run gave rl 113. The frame
  is **0x00C0402A**, found by sending marker values in each field of every listened-for ID: b0-9
  -> MKGS_TCM, b16-25 -> MKGES_TCM (raw - 512; 0x3FF = 511 = no limit, as the N3T builds read),
  b26-28 = gear. `CanFrames.step_2005` now sends it (gear 3, both torque fields 0x3FF, 2-bit
  flags 01, every update bit set, layout from `canmap.layout`) while B_AUTGET is set.
- **20KPSC / 20KTHJ (20K* set, filled by canmap):** gear 3 came through, but the 20K* frame
  0x0042C02A has the torque-limit request at b48-57 (MKGES_TCM), a field the N3T frame it is
  mapped from has elsewhere, so the fill left it 0 = limit to zero torque: throttle 11 %, rl 5.
  `step_mapped` now sets every 10-bit field of a frame mapped from an N3T gearbox frame
  (0x0080402A / 0x02A00022) to 0x1FF, on automatics only.
- Manuals (B_AUTGET 0) get exactly the frames they got before. B_AUTGET is read from each
  software's own PID table (every file in the catalog has it).
- **10MMHJ (1999-2002 set):** its gearbox frame is **0x0020003A** (b0-9 -> MKGS_TCM, b16-25 ->
  MKGES_TCM / MKMX_TCM, raw, 0x1FF = no limit; b10-12 = gear). The plain mapping filled it from
  the brake frame: torque cut (MIFA 57000 -> MISOLV 7500), throttle 11 %, rl 20. `step_mapped`
  now sends it built from its layout (gear 3, no limit, update bits toggled like the other early
  frames) on automatics: rl 20.2 -> 70.9, still only SFPWFS stored. Survey after: no other change.

### Survey (15 Dec), `python car/survey.py`, ME7_SPI=3

Same drive as before; rl at 4000 rpm before / after the gearbox frames. "Faults" = stored (bit 12).
44 softwares in `catalog.BINS` (50QGHJ, 50QFHJ, 50WRHJ-Z6, 40GMHJ, 40LLHJ and some 10-series
files from the table above are not in it now).

| Software | Not found (of 50) | rl before | rl after | Faults stored | Pending |
|---|---|---|---|---|---|
| 50GPHJ | 0 | 85.8 | 86.1 | 0 | - |
| 50GSHJ | 2 | 116.9 | 116.9 | 0 | - |
| 50GMHJ | 0 | 86.1 | 86.1 | 0 | - |
| 50GRHJ | 0 | 116.9 | 116.9 | 0 | - |
| 40GPHJ | 0 | 113.8 | 113.9 | 0 | - |
| 40GSHJ | 2 | 120.0 | 119.9 | 0 | - |
| 40LPHJ | 15 | 70.6 | 70.2 | 0 | - |
| 40LRHJ | 15 | 70.5 | 70.6 | 0 | - |
| 40LNHJ | 15 | 70.4 | 70.7 | 0 | - |
| 40LISC | 17 | 68.8 | 68.3 | 0 | - |
| 40LKMA | 14 | 68.3 | 68.5 | 0 | - |
| 60GPHJ | 2 | 29.4 | **112.7** | 0 | - |
| 60GSHJ | 2 | 57.7 | **140.9** | 0 | - |
| 60LPHJ | 16 | 89.4 | 89.4 | 0 | - |
| 60LRHJ | 15 | 89.6 | 89.5 | 0 | - |
| 20NHHJ | 15 | 97.8 | 98.6 | 0 | SFPTA |
| 20NCHJ | 14 | 81.0 | 80.9 | 0 | SFPTA |
| 20NKHJ | 17 | 81.0 | 81.0 | 0 | SFPTA |
| 20NDMA | 14 | 93.8 | 93.7 | 0 | SFPTA |
| 20NGHJ | 15 | 81.1 | 81.1 | 0 | SFPTA |
| 20KPSC | 16 | 5.1 | **89.7** | 0 | - |
| 20KTHJ | 17 | 5.2 | **85.7** | 0 | - |
| 20FEMH | 20 | nan (RL_W not found) | nan | 0 | SFPTM |
| 30NESC | 19 | 63.9 | 63.8 | 0 | SFPTA |
| 10MMHJ | 19 | 19.9 | 20.2 (70.9 with its gearbox frame) | 1 SFPWFS (immobilizer, on purpose) | - |
| 20N0MH | | error (incomplete read) | | | |

Out of scope (ME7.0, 24 MHz / 512 kB), unchanged: 20FWHJ 0.0, 20FMFP 8.3, 20FKTH 4.2, 20FVHJ 0.0,
20L0MH 2.7, 20R1HJ 11.2, 10ERHJ 2.2, 10EVHJ 9.4, 10J0MG 2.8, 10R1HJ 7.7, 1XEBMH 2.3, 1XEIMH 1.7,
1XEKMH 9.2, 00ENFP 9.1, 00EPFP 9.1, 00EVHJ 2.2, 0XEKMH 9.1, 30EUHJ 8.5, with 3-7 faults stored
each (SFPBREMS, SFPDSVLU, SFPKPE, SFPNWE, ...).

No regressions: every software keeps its stored and pending faults, and every rl other than the
four automatics is within 1 % of the run before the change.

### Notes on the 24 MHz / 512 kB builds (out of scope, nothing changed)

Found on 20FWHJ and 10J0MG in scratch runs, kept for later:
- **SFPBREMS:** second-bank word 11 is an analog brake-pedal sensor there (its unpacked copy is
  the PID table's UBR_W on every 24 MHz / 512 kB build, and on no later one); the bench feeds it
  the accelerator. Held at 640 (real-car UBR_W 643) the path tests OK on both.
- **SFPDSVLU / SFPDSL:** the boost sensor is on-chip ch14 (20FWHJ 0x2A3AE: tag 14 -> UDSL_W
  0x3001F6), not bank word 10; the bench leaves ch14 at 512 = ~1330 mbar. Raw 390 (1013 mbar)
  clears both.
- **Open:** SFPKPE / SFPNWE (power stages, set at key-on; no single input pin, analog input or
  SSC chip select clears them; the 2003+ builds' P6.7 line is not it), and the throttle: the
  ECU's measured angle WDKBA stays 0 whatever the on-chip channels read, so the controller
  saturates (20FWHJ blade at the stop, 10J0MG SFPDK then motor off). Needs the code that writes
  WDKBA traced to its input before a throttle model for this body can be written.
