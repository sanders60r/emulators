# Virtual 50GPHJ car: what had to be modelled for a clean WOT pull (26 Nov 2026)

Follows `PEDAL_ETC_50GPHJ.md` (pedal, throttle, boost control, coolant, immobilizer).
Code: `car/carsim.py` (Car, KnockIC, CJ125, CanFrames), `car/canbus.py`, `car/engine.py`.
Test: `car/pull.py` (3rd gear from 2000 rpm, pedal 0.6).

## Result
The pull now runs from 2000 rpm to the 6800 rpm limiter with no torque cut:
boost ~2.2 bar, rl ~165-172 %, rlsol follows rlmax, lambda 1.00 -> 0.90 from ~3500 rpm
(component protection) -> 0.79 above 6000. The two earlier cuts are gone:
- **~4600 rpm**: the vmax speed limiter (vehicle config byte missing + wrong VFZG_W scale).
- **~5900 rpm**: knock safety mode (knock IC not modelled) and then nmax 5800 (speed signal fault).

## Fixes, in the order found
1. **SSCCON error flags (CJ125, SFPICLSU / SFPHC05).** SSCCON bits 8-11 are the error-detect
   *enables* while SSCEN = 0 and the error *flags* while SSCEN = 1. Plain RAM kept the enables,
   so the CJ125 job driver (0x32A3E: sets SSCEN, reads SSCCON & 0x0F00) saw an error on every
   frame: job status 0x83 -> parser 0x6EAC8 error path 0x6ECB0 -> F58A bit 7. Fixed with a
   read hook on 0xFFB2 in `Car` (flags read as 0 when SSCEN = 1). Parser now fills
   F586 ident 0x63, F589 diag 0xFF.
2. **SSC chip select = output pins only** (`periph.py`, `SSC.w_tb`). Input pins that toggle by
   themselves (crank P2.15, cams P2.8/9, PWM inputs) were taken as the chip select of the
   next frame, so CJ125 frames went to "P2.15" at high rpm. Now skipped when DPx = 0.
3. **Vehicle configuration bytes 0x304000-0x30400A.** A real car gets them from the CEM over
   CAN and keeps them in EEPROM (mirror 0x3034BC); init (0xA6A8) takes the EEPROM copy, which
   is empty in the bench. Byte 0x304009 selects the vmax limit (0xA5EE): table 0x1BEC1 /
   0x1BECC, entry 1 = 32000 = 250 km/h; 0 -> default 0x1BEE2 = 23040 = 180 km/h. Values copied
   from Alex's car (alexS0r dump; the same in every 23GPPVDC dump): `ea 00 02 01 03 02 4b 4b 02 01 05`.
4. **VFZG_W is 1/128 km/h**, not 0.00485 (that is MPH per bit). The old forcing made the ECU
   see 1.6x the real speed.
5. **Speed limiter** found on the way: controller at 0x50000 (FD22.5), limit 0x304F3C,
   pulls MILSOL_W (0x301AE0) down in steps.
6. **Knock IC (`KnockIC`).** Integrator output = on-chip **ADC channel 15**, read by injection
   (0x3FDA8, R12 = 15) at window start (0x7A772 -> IKRMA 0x301506) and window end
   (0x7A602 -> 0x3026B4). Window = P8.0, set/cleared by the CC16 ISR 0x7A70A (length TMFLN_W).
   The model sets ch15 on the P8.0 edges (port write hook), so both reads see exact values:
   - start = 148 raw (IKRMA 37, as in the real dumps; offset check 0x7C0B0 wants 37 +- 12),
   - rise = 4 * RKRN * 2^(VKR - 6), RKRN = 300 * (n/3000)^2, VKR = gain stage of cylinder
     (0x301518 + 1) % 5 — the IC gain follows the ECU's gain stage, otherwise the gain
     adaptation runs away,
   - test pulse (P3.5) adds 1200 raw/ms (check: rise >= 189 >> 2 units).
   Checks it satisfies: offset (SFPKROF), zero test IGOD_W > curve 0x162A0 (SFPKROF),
   RKRN_W within the rpm limits 0x3028DE / 0x3028DC (0x7C50A; cylinders 1-2 sensor 1,
   3-5 sensor 2 -> SFPKS1 / SFPKS2). Any of these faults sets B_KRDWS (FD42.14) ->
   knock safety retard and nmax 6000.
7. **nmax 5800 with a vehicle-speed fault**: 0x4FB02 — SFPVFZ (0x303C1E) bit 0 -> nmax =
   0x15850 = 5800 instead of 0x1584E = 6500 / 0x15858 = 6800.
8. **CAN** (`car/canbus.py` + C core). The C167CS has **two** CAN modules: CAN1 at 0xEF00
   carries the ECM's transmit frames, **CAN2 at 0xEE00 its receive frames** (Volcano table at
   flash 0x106BE). The core now gives the message control registers their 2-bit field
   semantics (10 set, 01 reset, 11 unchanged); `CanBus` completes transmissions (TXRQ off,
   TXOK) and delivers queued frames into matching receive objects (NEWDAT, MSGLST, RXOK).
   `CanFrames` sends the ABS speed frame every ~20 ms, replacing the VFZG forcing.

## 50GPHJ CAN identifiers (29-bit)
CAN1 transmit: 0x0062401E, 0x0080401E, 0x00A20016, 0x00F00006, 0x01200021, 0x01400006,
0x01600012, 0x10C00002, 0x11C00002, 0x18DAF110 (diag answer). CAN1 receive: 0x000FFFFE
(tester), 0x18DA10F1 (diag).
CAN2 receive (frame buffer in XRAM): 0x00224024 (E0D8), 0x0042406C, 0x00C0402A (E128),
**0x00E24026 (E0D0, ABS speed)**, 0x01A2402A (E118), 0x01C00026 (E120), 0x10400020 (E0E8),
0x10600020 (E108), 0x10A2407C (E100), 0x11000022 (E130), 0x11100024 (E110),
0x11220028 (E0F0), 0x11A00020 (E0F8), 0x18DB33F1 (E138).
The 2003 Bosch list in the project (ME7.0.1 N3T) has other identifiers for the same frames;
the bit numbering is the same (b0 = LSB of the last byte).

Volcano signal read: `CALLS 0E:3ACE` with a descriptor handle (page 4): [+3] byte count,
[+2] shift, [+4] last byte in the buffer, [+6] update mask, [+8] update byte, [+0xA] frame
received byte. Flags bound to signals: table 0x11A24 (handle, flag byte, mask).

ABS speed frame 0x00E24026: bytes 6-7 = speed, 0.01 km/h (handle 0x624 -> 0x3025AA ->
x100/78 -> VFZG_W 0x3029C6); update bit byte 2 bit 6; QF byte 4 bits 2-3 = 01.

## CAN receive frames added (later on 26 Nov)
`CanFrames` now also sends (layout from the ECM's Volcano descriptors, checked against the
signals the ECM decodes):
- **0x00224024 BCM** brake pedal sensor: update bit byte 1 bit 6, QF_UBPAC byte 4 bits 3-4 = 3.
  Without it (or at 20 ms instead of 10 ms) SFPBREMS.
- **0x11100024 SWM** cruise buttons: buttons byte 6 bits 2-6 (0 = none; 0x1E = lever fault),
  check byte 4 bits 2-6 = ~buttons, sequence byte 3 bits 2-4, update bit byte 6 bit 7.
  Clears SFPFGRH.
- **0x10A2407C CEM** global parameters, block 1: SignalConfigID in bytes 6-7, sent as the
  ECM's nodeconfID (0x010A, from its own Volcano constant) and as its complement in turn.
  Clears SFPIDE.
- ABS speed (0x00E24026) and BCM frames every ~10 ms, the others every ~20 ms / 200 ms.
Second analog bank word 5 is the **E-box temperature** (0x3FE5C -> 0x301944 -> TEBX 0x30400B),
not the knock integrator (that is ADC ch15): 433 raw gives TEBX 129 as in the real dumps.
Clears SFPTX and SFPELS.

## Fault-free pull (26 Nov, evening)
The pull now runs key-on -> idle -> cruise -> WOT to the limiter with **no fault path set**
(every SFP word 0x2002 or 0) and no reset. What it took:

**Throttle power-on test (SFPDVEF / SFPDVEUB).** P2.11 is the H-bridge **disable** (FD66.12,
set together with F440 = 0 at 0xC73F6); the bench had it backwards, so the blade sat at
limp-home while the ECU drove it for the key-on test. With the polarity right the test runs
state 1 (open to learned stop + offset, must pass a threshold within 14 cycles) -> 2 -> 3
(spring back) -> 4, then the lower-stop learn 0xC7EEA (phase 0x301779: push closed with duty,
average pot 0x301952, window checks). That takes ~2 s; cranking earlier aborts it on engine
speed (0x9775 = 0x18, 0x301655 = n / 10 rpm > 25) -> SFPDVEUB. `Car.start()` now waits for
FD6C.5 (test done, 3 s max) before cranking, as a driver does at key-on.

**Cams (SFPANWSE / SFPENWSE).** New angle cam model in the core (`cpu_cam2`, `Emu.cam2`):
intake CC8 / P2.8, exhaust CC9 / P2.9, up to 8 windows over 720 deg, sub-slot timing, per-cam
VVT shift. The ECU captures falling edges (CCM2 = 2) and wants **4 per 720 deg, 180 apart**
(adaptation WNWSP_W_1..4 default 8000, 19520 ... in 1/128 deg crank). Edges at 131 + 180k deg
give WNWE_W = WNWSE_W = 3136 (park), WNWISE_W ~ 0. Teeth of 150 / 30 / 90 / 60 deg: the phase
check needs the cam high at one crank gap and low at the other (equal teeth -> SFPPH 3403).
Solenoid feedback: second bank words 3 / 6 (ch19 -> 0x3012CE, ch22 -> 0x3012E4) read the
low-side driver directly: battery level (Alex's car: 231 / 230) except a low sample with
probability = duty (0x301A84 / 0x301AA4). Constant mid-scale = short to ground (FD18.9, 3203);
constant high = open circuit at duty >= 5 % (FD18.10, 3103).

**Lambda (SFPICLSU / SFPLSV).** `Engine.lambda_sensors`: exhaust lambda = lamsbg (0x30294A) /
fr (0x30281A) x `fuel_err` (perfect injectors; rl_w / rk_w is not usable, rk_w carries the
ECU's adaptation / purge terms). Wideband ch6 = CJ125 UA: 1.5 V (raw 307) at lambda 1 and
whenever the ECU puts the CJ125 in calibration mode (INIT1 bit 2, 0xDC during sensor
warm-up), otherwise servoed until LAMSONI_W reads the model lambda. In calibration the ECU
learns KUSVKFT_W (0x3035D2, integrator of 3072 - 10 x raw); a wrong UA there ran it past +-205
-> SFPICLSU 3103 (and SFPLSV 0101). Now it settles at 2, the value in Alex's car's dump.
Post-cat narrowband ch7 -> USHK (~0.94 x raw + 38): 126 at lambda 1, ~205 rich, ~46 lean.

**Monitoring ASIC (reset 0xDD60C on some tunes).** The ECU's 40 ms check (0xDD354) compares
the question in each ASIC frame with the one it expects next (0x300E6B): -1 on a match, +3 on a
miss, reset at 13 (0x30335D). The stand-in stepped every 4 frames and slipped under load
(10 ms frames ~11.9 ms at 5000+ rpm). `Car` now sets `e.um.sync` so the question follows the
ECU's check, as a real module does once it has the answer. The answers themselves are still
not checked (ASIC error count held at 0).

**VVT (26 Nov, evening).** The cams now move and the ECU controls them in a closed loop.
There were three blockers:
1. **Stored cam-system flags.** The release B_NWS (FD16.14, set at 0x4451A) needs 0x30128D
   bit 6. That bit comes from 0x30318E bit 0, "both cam diagnoses passed" (0x46698). It lives
   in the EEPROM mirror at 0x303180, the same block that holds the part number and VIN. A
   bench with an empty EEPROM never has it. All three real S60 R dumps hold 0x30318D / 0x30318E
   = F0 / 01, so `Car.LEARNED` now sets them. Without them, B_NWS = 0 and the cam map output
   (0x300EBE) stays at park.
2. **On-chip PWM module (C core).** The cam solenoids run on PWM channels 0 / 1 (period
   PP = 1250 at fCPU/64, about 500 Hz). The cam controller (0x49E40..) runs only after the PWM
   interrupt (PWMIC 0xF17E, ISR 0x3FCE4: T1 time -> F2BC / F2BA, FD14.14 / .15 -> 0x301293.0).
   The core did not model the PWM module, so the duty stayed at its key-on value.
   `pwmmod_tick` now counts PTx up to PPx (edge or centre aligned, fCPU or fCPU/64), sets
   PIRx each period and raises PWMIC when PIEx is set.
3. **Phasers.** `Car.move_cams`: the solenoid duty (0x301A84 intake, 0x301AA4 exhaust) moves
   each cam at up to 150 crank deg/s away from the 45 % holding duty (TANWRHFE/A in Alex's
   car: 114/255). The range is 0..48 deg advance. Park is at a low duty, with the spring.

Result on stock 50GPHJ: idle stays parked (duty 8 %). Under load the targets come from the
map (for example intake WNWSE 1434 = 11.2 deg, exhaust 1502 at 4000 rpm). The cams settle
there with the ECU's deviation DWNWE / DWNWA within +-0.4 deg, at a duty of 45 %. Both return
to park at idle. No resets. In the WOT sweep the ECU's own load model now follows its request
(rl ~ rlsol from 3000 rpm; before, rl overshot by up to 25 % with the cams parked), so pull and
tune-check numbers differ from the earlier runs.

The cam wheel model needed one change: the third tooth is now 60 deg (was 90). With 90, a cam
advanced more than 41 deg read high at both crank gaps, which set the phase check SFPPH.

Still not modelled: the immobilizer challenge-response (override FD54.6 stays). The engine
model's airflow does not depend on cam timing yet: the ECU sees its cams move, but the virtual
engine breathes the same.

## Running-engine models: fuel, purge, catalyst, drive cycle (16 Dec 2026)

Commit 5a7802f. All in `car/engine.py`; harness `car/drivecycle.py`. Works on every 40/50 build
(addresses per software from the PID tables).

**Fuel.** The engine lambda is now the air over the fuel the ECU actually injects:
`rl / (rl/lamsbg x fr x fra + rkat - rkte) x inj` plus the purge vapour. Before, lambda came from
lamsbg alone, so the adaptations had nothing to learn (FRA_W stuck at 1.0, RKAT_W 0/-1).
`Engine.inj` is an injector error (1.08 = 8 % rich). Result: RKAT_W learns it with the right sign
(50GPHJ inj 1.08 -> -0.70 %, H10 0.93 -> +0.84 %). FRA_W (multiplicative) needs long part load.

**Canister and purge valve.** `Canister`: load in grams (default 40 of 120), vapour fraction
0.55 x load/120. `purge_step`: the valve flow is set by the ECU's own duty TATEOUT and the manifold
vacuum (3.4 kg/h at full duty, opening at 7.5 %). The ECU's vapour estimate FTEAD_W (default 6.57 =
14.7 x vapour fraction) follows the truth: 2.5 vs 2.6, 7.9 vs 8.0 full, 0.3 vs 0.1 empty.
Taking the flow from the ECU's MSTE_W instead failed the valve test: the ECU holds MSTE_W at 0
while it ramps the valve (B_DTES, TATEOUT 0 -> 100 %), so no flow arrived and SFPTES stored
(40LRHJ, 50QKHJ, 40LKMA). With the valve model SFPTES = 2002 (tested, OK); `purge_ok = 0` (stuck
valve) stores it, as it should. Purge gas bypasses the MAF.

**Catalyst and rear O2.** `Catalyst`: an oxygen store (`osc` g, default 0.3; ~0.03 for an aged
cat) filled by lean and emptied by rich exhaust, with slip near full / empty and breakthrough when
saturated. The post-cat sensor sees what comes out. Without slip the rear voltage swung hard and
stored SFPLASH. Result (2005+ builds): rear heater B_HSHE on after the dew-point timer (B_ATMTPK,
~40 s of cruise), rear trim loop B_LRHK on 50GPHJ / Z5 / 40GPHJ, catalyst monitor complete.

**Torque idle.** `idle_model = 'torque'` (default; `'follow'` = old behaviour): once idle has
settled, rpm follows the ECU's indicated torque MIIST_W against a loss line, so the idle controller
(DMLLRI_W) closes a real loop.

**Wheel speed.** A constant ABS speed at steady cruise stored SFPVFZ (stuck-signal check, 50GPHJ
0x939CA): the speed now carries a 0.05 km/h ripple.

**Drive cycle (`car/drivecycle.py`).** Phases idle / drive (PI driver on the pedal) / coast /
stop; samples flags and values by PID name every second, records when each fault path stores, and
at the end asks for OBD mode 01 PID 01 over CAN (0x18DB33F1 -> 0x18DAF110). The released pedal is
0.08 (0.0 is below range: SFPFP1P/SFPFP2P).

    python car/drivecycle.py --jobs 8 --cycle obd --json out.json 50GPHJ 40LRHJ ...
    options: --cycle short|obd, --cold 20, --inj 1.05, --osc 0.03, --canister 110, --rows rows.json

OBD cycle (22 simulated min), 8 builds, 0 resets: B_LR / B_LRA on all; B_DTES on all; B_HSHE and
catalyst monitor complete on all 2005+; PID 01 answers `41 01 00 07 65 64` (no MIL, misfire / fuel
/ components / catalyst complete; evap, O2 sensor and O2 heater not yet). Still storing in drives:
SFPKRNT (knock zero test: the knock input has no noise) on all; SFPEGFE (charging plausibility,
60 km/h) on the 50 series; bench inputs SFPHTRM (fan module), SFPFST (fuel level), SFPNDR (fuel
low pressure). The -2004 identifier builds (50QKHJ, 40LRHJ, 40LKMA) give no PID 01 answer on
0x18DB33F1.

## Misfire (16 Dec 2026)

**Generator (C core).** `cpu_crank_misfire` / `FastEmu.misfire(prob, amp, offset)`: the 720 deg of
the 60-2 wheel are split into 5 firing segments of 24 tooth slots (segment 0 = the first 24 slots
after the gap). Each segment misfires with its own probability; a misfiring segment's tooth periods
stretch by `1 + amp x sin(pi x)` across it (the crank slows while that cylinder should fire).
`FastEmu.misfires()` counts what was generated. `Engine.misfire = (index, rate)` drives it with
amp = 0.4 x load x (800/rpm)^2 (capped at 0.6); `drivecycle.py --misfire INDEX:RATE`.

**What the ECU sees (probe, idle, 50GPHJ / 50WRHJ-H10 / 40LRHJ / 40LKMA, identical).** A
misfire in segment k moves the roughness value LUTS<(k+2) mod 5 + 1> (strongly positive; the
next index goes negative as the crank recovers) and the counter FZABG_W_<same index>:

| segment after gap | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| LUTS / FZABG index | 3 | 4 | 5 | 1 | 2 |

So the counter index is the ECU's ignition segment, fixed at two segments from the gap; LUTS and
FZABG share it. In a drive with 10 % misfire on index 1, FZABG_W1 carries the count (FZABGS_W the
sum; both reset at the end of each counting window, IVZABG_W = 2500). Detection pauses at idle
(B_MDSTOP_M set), which is why idle counts stop after the first few. 40L builds have no per-index
FZABG names in their PID tables (only FZABGS_W). An idle dead cylinder needed amp 0.4 to count;
smaller dips move LUTS but stay under the threshold. No SFPMDxx stored in these runs (2002 =
tested OK): the counts stayed under the emission threshold.

**Backlog #18 (index vs cylinder).** Not settled by the crank alone: which physical cylinder fires
in segment 3 depends on where cylinder 1 TDC sits relative to the gap (and on the coil wiring).
The next step is a stored misfire fault (SFPMD01..05 -> its DTC = the cylinder number the ECU
reports) or the ignition output pin per segment.

## Knock: zero test and knock events (16 Dec 2026)

**Zero test (SFPKRNT).** For a zero-test window the ECU sets P3.6 (B_DNT FD42.0, 50GPHJ
0x7A614 / 0x7A62A): the knock IC input is grounded, and the integrator gradient over that window
(IGOD_W 0x3028BE = rise / TMFLN_W, 0x7A592) must stay **below** curve 0x162A0 (check 0x7C1B6,
active between DKROKU = 1000 rpm and 5200 rpm). `KnockIC` added engine noise to that window too
(IGOD 2754..5762 against a limit of ~430..860), so SFPKRNT stored on every build once a drive
passed 1000 rpm. Zero-test windows now rise by 4 raw (offset only): IGOD 33..78, no SFPKRNT on
50GPHJ, 40LRHJ, 50QKHJ (commit 2c38944). The earlier note that this curve feeds SFPKROF was wrong.

**Knock events.** `KnockIC.knock = (prob, size[, cyl])`: in a measurement window (of cylinder
`cyl`, the model's index, or any) the noise rise is multiplied by 1 + size with chance prob;
`KnockIC.knocks` counts them. Harness: a phase may end in a dict of extras,
`('wot', 8, {'knock': (0.3, 2.0)})`; new phase `'wot'` (pedal 0.6 = full request, up-shift at
6000 rpm); per-second log of `zwout`, `wkrm`, `dwkrz_0..4` (addresses from the curated logging
XML; they are not in the PID tables).

Result (50GPHJ, WOT 4500-6000 rpm, B_KR on): with knock on all cylinders (0.3, 2.0) the ECU
retards every cylinder, dwkrz_x down to -23.25 deg, wkrm 23.25, zwout from ~15 to -6 deg; all
back to 0 within seconds after the knock stops. The same on 40LRHJ (-19.5 deg). Knock on model
index 0 alone (0.5, 2.0) moved only dwkrz_0 (-3 deg), so the per-cylinder retard follows the
window; index 2 alone gave no retard in that run (not yet explained). B_KR is off at light-load
cruise (90 km/h), so knock there is ignored, as on a car. Not yet modelled: knock that follows
the spark advance (an octane / knock-limit model), and the knock adaptation tables over many
pulls. 40LRHJ stores SFPLDO (boost deviation) in the WOT phase: the turbo model is sized for the
50 series.

## Readiness (OBD mode 01 PID 01) and the oil temperature input (16 Dec 2026)

**READY (0x30A11A on 50GPHJ) is PID 01 byte D** (monitors not complete). The ECU clears its bits
at 0xC5594 from "monitor done this cycle" flags in the EEPROM mirror: bit 0 catalyst <- 0x30334E.0,
bit 2 evap <- 0x303347.0, bit 5 O2 sensor <- 0x303348.0, bit 6 O2 heater <- 0x303350.0. Each flag
is set once the fault paths of that monitor have been tested. After the 22-minute OBD cycle on
50GPHJ (`drivecycle.py` now returns every fault-path status as `status`), the untested paths
(status 0000) that hold the three open monitors are:
- O2 sensor: SFPLSV (upstream sensor response / ageing check);
- O2 heater: SFPHSV and SFPHSH (bank-1 heater checks; the bank-2 ones read 2002);
- evap: SFPDMTL (leak-detection pump, runs after key-off), SFPDTEV, SFPTESG.
Catalyst (SFPKAT 2002) is complete. Modelling the heater current / sensor response and a
key-off with the leak pump are what is left for full readiness.

**-2004 identifier builds (40LRHJ, 40LKMA, 50QKHJ ...) have no CAN diagnostics**: their CAN
message objects hold neither 0x18DB33F1 nor 0x18DAF110 (2005+ builds hold both). OBD and D2 run
on the K-line (ASC0) there, which the emulator does not model; read READY from RAM instead.

**Oil temperature.** TOEL (0x304DDB) is not a thermistor: it is decoded from the PWM oil
level / temperature sensor on **P2.6 / CC6** (capture both edges, CCM1 |= 0x0B00, CC6IC). The CC6
handler (0xD6CA4) collects edge times; a 9-state frame decoder (0x304DDC) fills high times
0x305734/36/38 and periods 0x30573A/3C; 0xD5E80 turns them into T1DUTY / T2DUTY / T3DUTY
(0x304DD8..DA, 1/256); TOEL = (T1DUTY - 0x33) x 256 / 0x99 between 20 % and 80 % duty (0 below,
255 above); oil level from T2/T3 (QUALOL). With no sensor signal TOEL keeps its init value
(TMOT-based, 0xD5E0C), which is why it never moved. TOELK_W (0x304F46) comes from CAN byte
0x304016 when flash 0x18426 bit 0 is set (0 on 50GPHJ, H10, 40GPHJ), else from 0x304053.
New in the core: `FastEmu.pwm_seq(k, [(hz, duty), ...])` (a PWM generator as a repeating pulse
train, `cpu_pwm_seq`; a new train of the same length takes over period by period, no restart).

**Oil sensor frame (decoded, modelled).** Edge times are T1 ticks (T01CON 0x424A: 0.8 us) plus
the T1 overflow count (0xF262, counted down in isr_T1); the decoder works in ticks / 50 = 40 us.
It keeps the last three (high, period) pairs (0x300DF4..DFE) and accepts them (0xD7494) when
- pair 1 (temperature) and pair 2 (level): period 0x992..0xBEA (98..122 ms),
- pair 3 (closing pulse): period 0x6B3A..0x811A (1.10..1.32 s), high time no longer than the
  mean of the first two periods.
Pulses are high first. T1DUTY = high1 / period1, T2DUTY = high2 / period2, T3DUTY = high3 /
mean period (all x 256); TOEL = (T1DUTY - 0x33) x 256 / 0x99, i.e. oil C = TOEL x 0.784 - 40 for
duty 20..80 %. The car (`Car.feed_oil`, on when the ECU has set CC6 to capture both edges on T1
and P2.6 is an input) sends 110 ms temperature and level pulses and a 1.2 s closing pulse
(4.6 % high); `oil_c` starts at the coolant temperature and follows it with a 300 s lag, up to
15 K warmer under load (`OIL_LEVEL_DUTY` = 0.5). Checked: TOEL follows oil_c within one step
(0.78 K) on 50GPHJ (0x304DDB), 50WRHJ-H10 (0x304E54) and 50QKHJ (0x3049AF); 40LRHJ does not set
up CC6 and has no TOEL (the model stays off). TOELK_W is unchanged (it comes from 0x304053 or
CAN, not from this sensor).

### O2 sensor readiness and the heater checks (16 Dec 2026, round 2)

**Front (LSU) heater check, SFPHSV (report 0x6893C, id 0x50):** passes when TKERLSU_W (0x30508A)
stays between 0x305068 (~685 C) and 0xB2DC (~800 C) for 600 x 100 ms (counter 0x30270A, start
value 0x1FF7E), with B_HSV.0 set for 750 x 100 ms (0x302702). The LSU model's ceramic time
constant was 9 s; with that the ECU's heater loop limit-cycled (+-25 K every few seconds around
~790 C), the window counter kept restarting and SFPHSV was never reported. LsuSensor.TAU is now
20 s and the heater bit is smoothed (HEAT_TAU 0.05 s): TKER holds within +-2 K, SFPHSV reports
"tested" after ~2 min and **the O2 sensor monitor completes** in the OBD cycle (PID01
06410100076544: misfire, fuel, components, catalyst and O2 sensor complete). Light-off from
20 C at full heater power is now ~25 s instead of ~12 s. 24/24 40/50 builds: 0 resets, 0 faults.

**Readiness collector (0xC5C62):** the heater bit (0x303350.0) needs, besides the front checks
(SFPHSV / SFPHSVE tested, bit 1 of their status), the rear ones: SFPHSH (id 0x4C, report 0x997FA)
and SFPHSHE. A status of 0000 at the end of a drive is not proof of "never tested": paths that
passed can read 0000 again (SFPHSV does in the OBD summary).

**Rear heater check, SFPHSH (still open):** passes when RINH_W (rear sensor internal resistance,
0x3027CE) stays below RINSH2_W (0x305308, falls with time after start) for 0x1A021 task cycles,
while 0x30165B.4 is set. That enable needs 0x3014B6.0, which needs a finished Ri measurement
(0x3014BA.3 from 0x3014B9.1 and FD56.11). The measurement (calc_USHK, 0x6F51A) runs a load pulse
on the rear sensor: FD32.7 every 200 calls -> FD32.3 -> FD32.9 -> FD32.13 (held 6 calls), and
compares ADC ch7 before and after. No port pin is driven from FD32.13 in the code (the load
switch is probably in an output stage reached through a word copy), and in the emulator the
chain stops at FD32.3 (FD32 reads 0x41 once warm). Next step: find what holds 0x3014B7.1 / .2
and which output carries the load, then lower ADC ch7 by Ri / (Ri + Rload) while it is on.

### Fuel level on CAN, and the evap leak test at key-off (16 Dec 2026, round 2)

**Fuel level (SFPFST fixed).** On the 2005+ builds the fuel levels come in CAN frame 0x11220028
(50GPHJ receive buffer 0xE0F0; descriptors 0x368 / 0x376 / 0x384 / 0x392 decoded at 0x57C30):
TFST2 b0-7 (update b53), TFST b8-15, QF_TFST2 b34-35, QF_TFST b36-37. The P2-2005 frame set did
not send it: TFST / TFST2 stayed 0xFF and SFPFST stored at ~95 s in every drive. With the frame
but QF 01 it still stored (type 2): 0x58CD0 sets B_CIKP.0 / .1 only for QF = 3, and 0x8B3B4 needs
B_CIKP.1 (0x3015EE.4) or counts to the fault. `CanFrames.step_2005` now sends the frame every
~100 ms with 0x30 + 0x30 (FUEL, FSTT_W 480 = 48.0 l, units 0.1 l; 2 x 0x60 read as 96 l,
over the 66 l "full" threshold 0x23534) and QF 3. SFPFST no longer stores; 24/24 40/50 builds
0 resets, 0 faults.

**Key-off (probe, not yet in the drive harness).** Clearing KL15 (behave.kl15_pin, P2.10) and
stopping the crank takes the ECU into after-run (B_NACHLSTP 0x1624 -> 0x8004 -> 0x6000 within
~45 s). The leak test (DM-TL, state ISADMTL 0x30A058) stays at 0x0A (idle): it only starts when
AKTLAUF_W (0x30A250) is set, and that comes from the request mask 0x30A24E built in
calc_AKTLAUF_W (0xA5A9E), which reads TUMG, TMST, B_FSTTVAL, B_ABSMODE, B_DMTLLHV, B_FAEVZ, the
ambient-pressure window 0x302DC4 in 28160..40960 (0x241BC/BE) and an engine-ran latch
(0x300A00). The mask stayed 0 after a warm idle; with the fuel level now valid the next step is
to log those inputs through a longer drive and key-off and find the one that stays false. After
that the pump current (IPT* words, ADC) has to be modelled for the test itself (reference leak,
then tank pressure build-up), which is what SFPDMTL / evap readiness wait for.

### Throttle body flow follows the ECU's own map: SFPEGFE fixed (16 Dec 2026, round 2)

SFPEGFE (throttle-model plausibility, report id 0x2C at 0x8D66C) stored 3203 in every drive at
60..90 km/h. The ECU predicts the throttle air (msdk_w 0x302BD4 = msdkue_w x KLAF(ps/pvdk), 0xACFCC)
from its flow map KFMSNWDK (50GPHJ 0x16678: 16 angles x 6 rpm, 0.1 kg/h at 1013 mbar / 273 K,
read at 0xAC68A) and adapts a gain FKPVDKG_W (0x303A7C) and part-load factor FKPVDK_W against the
MAF. The bench's cos() blade flowed only 0.55..0.7 of the map at part throttle, so both ran to
their floor (13927 = 0.85) and the check failed. `Engine.area()` now takes the map's last rpm
column (the blade alone; the lower columns are the ECU's rpm limit, which the cylinder model
gives by itself) at the ECU's own angle, 16 x WDKBA_W with WDKBA_W = 5.3 x (raw - STOP - 3.5),
plus the old leak. The map is found by shape in every 50G/50WRHJ build and in 50WRHJ-Z5/Z6,
40GSHJ, 40GMHJ; the others keep the cos() blade. Result on 50GPHJ, 30..120 km/h: FKPVDKG_W
1.00..1.04, no SFPEGFE. Idle now settles at 713 rpm on the ECU's target (NSOL_W 720); the old
blade sat at 778 with the controller out of authority.

### Knock that follows the spark advance (16 Dec 2026, round 2)

`Engine.spark_knock` (installed as `KnockIC.spark`): for each knock window, the measured
cylinder's angle (zwout + wkrm - |dwkrz_cyl|) against a knock limit
KL = 26.5 - 0.24 (rl - 100) + 2.8 (rpm - 2000) / 1000 + 1.2 (octane - 98) deg, fitted to 50GPHJ's
stock ignition with a 2..6 deg margin at WOT. Above KL: knock chance 0.25 per degree (max 0.8),
size 1 + 0.5 per degree (max 4); nothing below rl 70 % or 1000 rpm. A hand-set `KnockIC.knock`
still overrides it. `Engine.octane` (default 98) and `Engine.knock_model` (default on).
Results: 50GPHJ at 98 RON, WOT 4200..6100 rpm: 0 knocks, no retard; 40LRHJ at 98 RON: 0 knocks.
50GPHJ at 91 RON: knock from the first load steps; the ECU retards each cylinder 3..7 deg
(wkrm 3..6), and the retard decays and comes back as the angle crosses KL again, as on a car.

### Round 3 (17 Dec 2026): map coverage, evap leak test, rear O2 Ri (parked with notes)

**SFPEGFE on the builds without the map.** A 30..120 km/h drive on the 11 builds where the
throttle-map search found nothing (50QF/QG/QH/QK, 40GPHJ, 40LL/LP/LR/LN, 40LISC, 40LKMA): no
SFPEGFE. 40GPHJ does have the map (0x16676; its last column runs to 36987, over the old
30000 limit, now 40000): 13 of the 24 builds now use it. 40GPHJ stores SFPLKVDK 3203 at ~100 s
at 50 km/h with and without the map (not the throttle model; not yet looked at).

**Key-off in the harness.** New phase `('keyoff', s)`: KL15 pin low, crank stopped, after-run
for s seconds (ends the drive).

**Evap leak test (DM-TL), parked.** calc_AKTLAUF_W (0xA5A9E) builds the request AKTDMTL_W
(0x305374) from condition bits whose bit numbers are calibration bytes 0x1A18A..0x1A194. After a
`--cold 20` start, a 50/90 km/h drive and key-off, bit 8 (cal 0x1A193: the cold-start
condition 0x301715.0, start temperature TMST <= ambient TUMG + 9 raw) is set: AKTDMTL_W =
0x100. The schedule word 0x30539E (0xA6E08) stays 0: it is AKTDMTL_W minus inhibit masks chosen
by the state flags 0x301713 (.3 / .6 / .7, 0xA6C96): 0x305386 / 88 / 8C are the calibration
masks 0x24194 / 96 / 9A (0xFFE0 / 0x7FE0 / 0x0FE0) and all include bit 8. ISADMTL stays 0x0A.
Next: what the 0x301713 states mean at key-off, and which state lets bit 8 through. TUMG
reads 119 raw (41 C): the 2005+ outdoor temperature (CEM 0x10A2407C block 2) is still not sent.

**Rear O2 Ri and SFPHSH, parked.** The Ri measurement (calc_USHK 0x6F51A) needs B_ATMTPK
(exhaust dry, ~2 min into a drive; 3014B7.0 after a 100-call delay) and then pulses a load:
FD32.9 -> FD32.2 -> FD86 bit 6 (power-stage image sent over SSC, 0x7584E; FD84 on 50WRHJ-H*).
Without a load model the ECU saw no drop. `Engine.post_load_factor`: sensor Ri (150 ohm at
600 C, Arrhenius 6000 K) against the ECU's 4225 ohm load and 23500 ohm input (0x211C4 / 0x211C8);
the output is found by code shape in 9 builds. The ECU now reads Ri 5..10 (threshold RINSH2_W
falls 6080 -> 630). Note PostSensor runs very hot with its heater (0.8 x gas + 650 C), so Ri
is near 0; a real post-cat sensor sits nearer 400-600 C. SFPHSH still is not tested: its
enable 0x30165B.4 (0x995CE) also needs the engine-off (soak) time TABST_W > 120 (cal 0x23E6C),
the intake temperature over cal 0x1A01D, no overrun cut, and the heating time in a window.
TABST_W comes from a real-time clock (TENGON_L - TENGOFF_L, B_TABUHROF.3; 0xC138E) or
TABSUHR0_W, and the bench starts with no soak time. Next: give the ECU a soak time
(clock signal or EEPROM engine-off time), then recheck SFPHSH and O2 heater readiness.

### Round 4 (17 Dec 2026): rear O2 heater check, outdoor temperature, leak-test gating, SFPLKVDK

**Rear O2 Ri and SFPHSH: fixed.** Correction to round 3: the soak time was never the block.
TABST_W reads 65535 on the 2005+ bench (no clock, TABSUHR0_W default), well over 120. The
real faults were in the bench:
- The Ri load is a pull-up to the 5 V reference, not a pull-down. The ECU computes
  Ri' = 4225 x (U_on - U_off) / (U_ref - U_on) (0x6F910..0x6FA28; U_on = 0x3027D4 from F358,
  U_off = 0x3027D6 from F35A, U_ref = raw 1024). It then takes out the 23500 ohm input in
  parallel, and throws away any result with U_on <= U_off (0x6F936). The pull-down I modelled
  in round 3 made every result negative. `Engine.post_loaded` now solves the node: sensor EMF
  through Ri, 23500 ohm to ground, 4225 ohm to U_ref while FD86.6 (50GPHJ) is on.
- The heated sensor ran near 1100 C (gas x 0.8 + a flat 650). `PostSensor` now adds 350 K x
  (1 - gas part / 900 C), so it runs ~530 C in a 50/90 km/h drive.
With both changes, a cold 20 C start reads RINH_W 215..255 (ohm) from ~4 min into the drive.
3014B6.0, 30165C.5 and 30165B.4 set, and SFPHSH reports 2002 (tested, no fault).
The chain: B_ATMTPK -> 3014B7.0 after 0x211CA calls; the signal in its window (0x15E70..74)
and steady (|step| < 5, 0x15E66) -> B7.6 / FD32.6; every 200 calls FD32.7 -> FD32.3 -> B7.1;
FD32.9 / .12 switch the load; after 0x13817 calls FD32.13 ends; the samples are taken and
3014B9.1 / 3050EC (Ri) are set. 3014BA.3 plus counter 0x30473C > 0x18A84 gives 3014B6.0, then
30165B.4 (0x995CE) enables SFPHSH.

**Outdoor temperature (2005+ G builds, 50WRHJ-H8).** These builds do not take it from CAN.
They read a wired sensor on second-bank word 0: 0x301926 >> 2 = WTUM 0x3014DA, through the
curve 0x26A26 (50GPHJ) to TUMLIN and TUMG 0x304D30 (0xC216C). The real-car default 512 read
41 C. `Car.set_outdoor(t)` inverts each build's own curve, found by the code that reads it
(`outdoor_curve`), and `cold_start(t)` calls it. The default is 20 C (TUMG raw 91). Builds
without the curve are unchanged.

**Evap leak test: how it is scheduled (parked).**
- **Mode byte 0x3049BC (0xA6502).** It is 2 while the engine runs, 1 when the engine has
  stopped with the ignition still on, and 0 once the key-off after-run starts
  (B_NACHLSTP.15, set at 0x9148E when KL15 drops). The final schedule 0x30539E (0xA6E08)
  is a per-mode mask AND the filtered request:
  - mode 0: 0x305392 = cal 0x241A0 = 0xF780;
  - mode 1: 0x30538E = cal 0x2419C = 0xF080;
  - mode 2: 0x305394 = cal 0x241A2 = 0xD8C0;
  - mode 3: 0xFFFF.
- **Filtering.** The request first passes inhibit masks chosen by the state flags 0x301713.
  0x30538C = cal 0x2419A = 0x0FE0 is applied on every path (0xA6DA6), so request bits 5..11
  never reach the schedule. At key-off (mode 0) only bits 12..15 can pass.
- **Request bits.** The request AKTDMTL_W (0x305374) is built at 0xA5F8C. Each reason sets
  its bit (numbers in cal 0x1A18A..0x1A194):
  - bit 8: cold-start condition 0x301715.0;
  - bit 10: 0x301715.1;
  - bit 12: function flag 0x302632.11;
  - bit 13: 0x301712.1;
  - bit 14: 0x302632.5;
  - bit 5: 0x303330.0 with 0x301716.1;
  - bit 11: 0x301711.2;
  - bits 6, 7, 9 and 15 come from other flags.
  Each bit is gated by a counter-vs-limit mask, 0x305380 (counters 0x3049B2..BA against cal
  0x1A17C..84). 0x302632 / 0x302634 are function flags set by id at 0x5E1A0.
- **On the bench.** Only bit 8 is ever requested, and it is always filtered out.
- **0x301713 state flags.** They read 0xEA at key-off:
  - .1 no component faults (0xA61EE);
  - .2 = .1 plus no SFPTM / SFPVFZ plus 0x3018D8.2;
  - .3 ABS mode bit clear plus 0x302DC4 in its window (0x241C0..C2);
  - .4 cold-start window: TMST >= 0x1A196, TUMG between 0x1A19C and 0x1A19B, fuel level
    valid, standing, 0x300A02 and 0x3009FE;
  - .5 no B_FAEVZ;
  - .6 no 0x30332F.0;
  - .7 TNSE_W >= 0x241B8 (6000) plus fuel level valid.

Next: what raises request bits 12..15 (0x302632.11 / .5, 0x301712.1, bit 15), and a key-off
that holds them.

**SFPLKVDK on 40GPHJ: fixed.** The ECU models manifold pressure from load as
rl = (ps - pirg) x fupsrl (live FUPSRL_W x 0.3/65536 %/hPa, PIRG_W / 25.6 hPa). The bench
filled the cylinders with ve 0.88 x ps through zero, about 1.6x more air per hPa. At idle the
bench manifold sat at 175 hPa while the ECU modelled 380. In a full-load pull-away the
ECU's ps (2.0 bar) ran above the boost sensor (1.24 bar), and 40GPHJ's tighter check stored
SFPLKVDK 3203 (leak before the throttle, 0xD9636; PSPVDS_W over PSPVDSMX). Where the PID
table names FUPSRL_W and PIRG_W (all G and WR builds), the bench now fills the cylinders by
the ECU's own line. Load (%) goes to kg/h by the ECU's ratio MSHFM / (nmot x rl), learnt
while running steadily. The bench manifold now matches the ECU's ps model: 387 vs 390 hPa at
idle, 1118 vs 1110 under load. Q / L builds keep ve x ps.

**Evap leak test: what starts it while driving (17 Dec, round 4).** On 50GPHJ the in-drive
DM-TL test is requested after a refuel. The sequence:
- Refuel: the tank level rises while standing (fuel module 0x8B2A8: 0x3015EF -> 0x3015E0 .0 / .2).
- The leak test latches it as 0x303335.3 (0xAAD5E; cal 0x1A1A4 bit 0 enables this reason).
- The drive-test start (0xAAE36..0xAAF56) then needs:
  - a time since start TNSE_W > 1000 (cal 0x23FDC);
  - a speed >= 40 km/h (0x23FE2) once, then a steady speed: |vfzg - reference| <= 0.4 km/h
    (0x23FD6) above 3 km/h;
  - 0x3053C6 <= 0;
  - no 0x30171C.0 / .6.
- That sets 0x300ACE, then 0x30171B.1 and request bit 6 (TUMG > 0 C, cal 0x1A19A). Bit 6
  passes the masks in running mode (0x301713 .2 / .5 set, .4 clear) and mode 2 (0xD8C0), so
  0x30539E = 0x40.

New harness phase `('fuel', raw)` sets the CEM tank level. With
`('fuel', 0x10), ('idle', 60), ('fuel', 0x50), ('idle', 60), ('drive', 150, 70)` the test
starts (ISADMTL 0x0A -> 0x15) at ~10 s of steady 70 km/h. About 5 s later it drops back to
0x0A, with no DM-TL fault and evap readiness still incomplete. The pump current (IPTES_W
0x302BA4) is the average of 5 conversions of main ADC channel 4 (slot 3 of the sequencer,
0x75AB8 -> 0x302896..9E; x 0.2, then x 8 x 65536 / cal 0x1664A). The bench holds ch4 at 512.
Next: a DM-TL pump model on ch4 (reference-leak current, then a rising current as the tank
pressurises with the valve B_DMTLMV switched), and why the request drops after ~5 s.

**DM-TL pump current: parked at the monitoring module (17 Dec, round 4).** Correction to
the note above: "channel 4" is not the CPU's ADC. The pump current samples (0x300680..88 ->
0x302896..9E -> IPTES_W) are slot 3 of a request table (0x64688..0x646C0: type 4, count 5,
command words at 0x300676 = 0xE364, 0xE384, 0xE3A4, 0xE3C4, 0xE3E4).
- The commands go out in the 0x60-word SSC frame to the monitoring module (UM, chip select
  P6.4; built at 0x6436C, sent at 0x64938). The replies are parsed from that frame's answer
  (0x644F0: first byte 0x1E / 0x2E, then blocks tagged 0xCC / 0xEE at 0x6456C).
- The bench UM (periph.py) answers only the watchdog question / answer word and echoes every
  other word, so the parser never runs and IPTES_W stays 0.
- A DM-TL run (trace, refuel cycle): 0x0A -> 0x15 for ~870 bench steps -> 0x32 -> 0x0A, with
  no fault. A power-up check also runs: 0x0A -> 0x28 -> 0x32 -> 0x0A, request bit 11
  (0x301711.2).
- Not modelled on purpose. The same UM frame and watchdog drive the output-stage /
  injection shut-off, which is outside what this bench work may touch. Modelling the UM's
  ADC answer blocks would be the way to complete evap readiness.

**DM-TL pump current through the monitoring module (17 Dec, round 4, continued).** This
supersedes "parked" above. The bench module can now answer the ECU's data requests. It is off by
default; `ME7_UMDATA=1` or `Car.um_data = True` turns it on (`periph.UMAsic.reply`,
`Car.um_data_setup`).
- Answer frame, as the ECU reads it (0x644F0 / 0x64544 / 0x6456C):
  - word 0 = 0x781E;
  - words 4..0x3B go back to the RAM words the ECU copies them to (table 0x1C8A through DPP0 =
    the second analog bank 0xF52E.. and the switch inputs 0xFD94..). The bench sends each word's
    own current value, so nothing there changes;
  - from word 0x3C: one 0xEE block per answered request slot ((4 + 2n) << 8 | 0xEE, slot, n
    values);
  - word 0x5F = the sum of words 0..0x5E (0x64AC0). Without this checksum the ECU drops the
    frame.
- Word 1 (watchdog question / answer) and the start-up / strict options are untouched. Answer
  grading is identical with it on, and the 24-build survey with it on gives 0 resets and 0 faults.
- `DmtlPump`: the pump current answer for the pump slot (found by code pattern; 50GPHJ slot 3
  -> 0x300680).
  - Reference current raw 175 (IPTES_W ~4140, inside the ECU's window 2458..6554, cal
    0x2426A / 0x24268).
  - Tank phase (B_DMTLMV = 1): starts at 0.70 x the reference and rises with tau 150 s toward
    1.40 (tight tank).
- Result on 50GPHJ, refuel then 70 km/h:
  - pump, change-over valve and heater checks are tested and pass (SFPDMPME / SFPDMMVE /
    SFPDHDMTE 2002);
  - the test runs 21 (reference) -> 23 (valve to tank) -> 24 (tank current rising, 0x300A42
    counts up, timeout 0x300A3E = 95 s) -> 27 when the filtered current 0x300A26 passes
    0x300A32 (rough-leak threshold, ~0.76 x reference) -> 50.
- Why evap readiness is still incomplete: the in-drive request (bit 6) is a rough-leak-only test
  (AKTLAUF_W & cal 0x241CC = 0x1160 -> 0x301717.2; the fine-leak flag 0x300A5C = 0x301717.0
  needs AKTLAUF_W & 0x241CE = 0x2600 = bits 9 / 10 / 13).
  - Bit 10 = 0x301715.1: counts engine starts with TMST <= TUMG + 6.75 K (cal 0x1A197 = 9) in
    0x30A04A, and needs 2 of them (cal 0x1A186).
  - Bit 10 is allowed only in mode 0 (after key-off, mask 0xF780).
  - So the 0.5 mm test, and with it readiness, needs two cold-soaked starts and then an
    after-run.
- Next: a 'soak' / restart phase in the harness, and checking whether 0x30A04A survives key-off.

**Cold start: no coolant heat while driving (17 Dec).** `engine.Vehicle` (the hook in drive /
coast phases) had no `mdot`, so `CoolantWarmup` got 0 kg/h while driving. The coolant cooled
(42.7 C -> 37.5 C over 500 s) while the ECU's warm-up model TMRW 0x304977 rose (21.8 -> 48 C).
- SFPTM (coolant sensor; warm-up plausibility 0x94A62: fault if TMOTLIN < TMRW - 9.75 K) failed
  at 636 s.
- With SFPTM stored, 0x30166D.5 (= !SFGBKAT.6) stayed set and blocked the catalyst
  measurement.
- `Vehicle.mdot` now passes the engine's air flow on. Cold OBD cycle (20 C):
  - catalyst readiness completes (SFPKAT 2002), and SFPTM is no longer failed;
  - 6 of 7 monitors complete (evap open);
  - new: SFPLSUIP (wideband IP line) is stored at 958 s (drive 80 after the stop / idle), and
    SFPLSV goes pending. Neither shows on the warm cycle.
  - Being traced (the wideband diagnosis now runs with a warm engine during a cold-start
    drive).

**SFPLSUIP on the cold cycle: fixed (17 Dec).** 50GPHJ (0x6D21A..0x6D27C) checks the wideband
IP line during overrun fuel cut. After 30 calls of B_SA (and E_TES.1 / heater ready B_HSV.2),
UA10MO_W must read above cal 0x210EE (3482, lean); otherwise 0x301494.6 is set -> SFPLSUIP 3803.
- On a lift-off the ECU can set B_SA while TE_W is still non-zero, and the bench kept
  'burning'.
- The engine model now treats B_SA as no combustion (air at the sensors).
- Cold cycle 20 C:
  - 50GPHJ stores SFPHTRM / SFPNDR only (as before); 6 of 7 monitors complete (evap open);
  - 40GPHJ stores SFPHTRM only; 6 of 7 complete.
- Warm 50GPHJ: unchanged (O2-heater readiness needs a cold start).

**0.5 mm leak test: parked (17 Dec).** I tried a 'soak' harness phase: key-off after-run, then
everything back to ambient, then KL15 on and start again in the same emulator.
- The first cold start counts: 0x30A04A = 1, 0x301715.0 set.
- After the key-off, the restart loops through ECU resets (64 in 30 s) and the engine never
  runs, so the second count and the after-run test never happen.
- The restart is a power-on, which passes through the start-up checks this work must leave
  alone, so I did not chase it. I took the phase out again.
- 0x30A04A is not in the EEPROM mirror (0x3033BC.., 30 pages). Whether it survives a real
  power-off is open.
- Needed to finish: a clean power-cycle model (new boot, keeping only what the real ECU keeps).

**24-build cold-start OBD cycle (17 Dec, round 4).** Default bench (module data answers off).
Command: drivecycle --cycle obd --cold 20, 1358 s. 0 resets on all 24 builds. Readiness comes
from Mode 01 PID 01.

| Build | Not complete | Stored | Pending |
|---|---|---|---|
| 50GPHJ | evap system | SFPHTRM, SFPNDR | -
 |
| 50GSHJ | evap system | SFPHTRM, SFPLDRA, SFPMFB, SFPNDR | -
 |
| 50GMHJ | evap system | SFPHTRM, SFPNDR | -
 |
| 50GRHJ | evap system | SFPANWS, SFPHTRM, SFPLDRA, SFPMFB, SFPNDR | -
 |
| 50GNHJ | evap system,O2 sensor heater | SFPHTRM, SFPNDR, SFPVFZ | -
 |
| 50QFHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 50QGHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 50QHHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 50QKHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 50WRHJ-H8 | evap system | SFPHTRM, SFPMFB | -
 |
| 50WRHJ-H9Z | evap system | SFPHTRM | -
 |
| 50WRHJ-H10 | evap system,O2 sensor heater | SFPHTRM, SFPVFZ | -
 |
| 50WRHJ-Z5 | evap system,O2 sensor heater | SFPHTRM, SFPKS1, SFPKS2, SFPMFB | SFPTA
 |
| 50WRHJ-Z6 | evap system,O2 sensor heater | SFPHTRM, SFPKS1, SFPKS2, SFPMFB | SFPTA
 |
| 50WRHJ-Z8Z | evap system,O2 sensor heater | SFPHTRM | SFPTA
 |
| 40GPHJ | evap system | SFPHTRM | -
 |
| 40GSHJ | evap system | SFPHTRM | -
 |
| 40GMHJ | evap system | SFPEGFE, SFPHTRM, SFPMFB | -
 |
| 40LLHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 40LPHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 40LRHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 40LNHJ | (no PID01 / fault map on this build) | n/a | n/a |
| 40LISC | (no PID01 / fault map on this build) | n/a | n/a |
| 40LKMA | (no PID01 / fault map on this build) | n/a | n/a |

Notes:
- Evap is open on every build that reports (0.5 mm test parked, see above).
- O2-heater readiness stays open on 50GNHJ, 50WRHJ-H10 and the Z builds.
- Extra stored faults on some builds need a look of their own: SFPLDRA, SFPMFB, SFPANWS, SFPVFZ,
  SFPKS1 / SFPKS2, SFPEGFE, and SFPTA pending.
- The Q and L builds have no readiness or fault map in the harness: their "-" means not read,
  not clean.

**SFPVFZ / O2-heater readiness on 50GNHJ and 50WRHJ-H10: fixed (17 Dec, round 5).**
- Cause: the idle torque model capped rpm at 1700, but only ran while rpm < 1700. On builds where NMOT_W reads exactly 1700.00, the model dropped out at the cap, and the engine stayed at 1700 rpm, standing, in overrun fuel cut.
- The ECU check (50GPHJ / 50GNHJ 0x9377E; H10 0x94830..) then stored SFPVFZ 3803: speed < 4 km/h with B_SA, TMOT > 117 raw, 1520..4520 rpm, for 60 ticks. The front heater check (SFPHSV) never ran.
- Fix: `Engine.IDLE_NMAX` = 1680.
- Cold cycle (by the diagnosis run): 50GNHJ and H10 have only evap incomplete, no SFPVFZ. 50GPHJ is unchanged.

**2003-04 builds (50Q*, 40L*): readiness, full fault map, four bench faults fixed (17 Dec, round 5).**
- OBD readiness: these builds have no OBD on CAN (K-line only). PID 01 is now computed from RAM as their own K-line handler builds it (car/obdgen.py, 65d6157). The full fault-path block and its Volvo codes come from the flash; unnamed paths show as SFP#idx [ECM-xxxx].
- ECM-130A: the throttle flow map was not found (first point 31, not 0), so the bench used the cos() blade, and the throttle-model adaptation sat at its 0.85 floor. find_kfmsnwdk now falls back to the map found through its call.
- ECM-211A (50Q*): fuel pressure sensor ch14 (0xF7DA) is now fed as the setpoint read back through the sensor curve.
- ECM-4050: CEM_HS_03 fuel level QF is now 3.
- ECM-550A: 0x0162402A is now sent with a checksum and the alive counter the ECU expects.
- Short drive: all 10 builds, nothing stored, nothing pending, 0 resets. 50GPHJ / 40GPHJ unchanged.

**Z builds (50WRHJ-Z5 / Z6 / Z8Z): knock, gearbox frame, rear heater load, intake temperature (17 Dec, round 5).**
- SFPKS1/2: VKR_1 now comes from the PID table (addrs cache v19), so the knock IC gain follows the ECU. Before, RKRN 13952 against a limit of 820.
- SFPMFB: 0x11000022 is now sent on automatics; it gates 0x3025AE bit 12.
- Rear heater: find_post_load falls back to a BMOV with different bit numbers. This also covers 50GMHJ and 60GPHJ.
- SFPTA pending: on a cold start, TANS now follows ambient + 0.3 x (coolant - ambient).
- Cold OBD: Z5 / Z6 / Z8Z have only evap incomplete (O2 heater now completes), no SFPKS/MFB.
- Left on Z8Z: SFP#89 and SFP#90 stored (#90 at 5 s, there before these changes).

**Higher-boost G builds (50GSHJ, 50GRHJ, 50WRHJ-H8, 40GMHJ): SFPLDRA, SFPANWS, SFPEGFE, SFPMFB (17 Dec, round 5).**
- SFPMFB: the gearbox frame 0x11000022 is now sent on automatics (b6e7cd9).
- SFPANWS: the cam phaser holding duty now comes from the ECU (TANWRHFE / TANWRHFA, read once, 0.369) instead of 0.45. Builds with a 1000 rpm cold idle never learn the hold, so the cam had settled 5 deg short of target.
- SFPLDRA: turbo spool changed from (mdot-60)/400 to (mdot-50)/300. The driver now picks the gear by speed (a launch in 5th had lugged at 600 rpm).
- SFPEGFE: the throttle leak is now 3.9 kg/h (the ECU unlearnt MSNDKO) instead of AMAX*0.004 (9.4 kg/h).

**24-build cold OBD after round 5** (0 resets on all):
- 2005+ G and Z builds: SFPHTRM only, plus SFPNDR on 50G*. Evap is the only monitor not complete.
- Open:
  - 50WRHJ-Z8Z path 90 (ECM-951C, cat-heating idle target 1790 rpm, the bench rpm imposed at about 80 rpm/s: parked, needs torque-driven rpm);
  - 50WRHJ-H9Z / H10 SFPLLRH 3103 at about 890 s idle (warm idle above target, integrator at its lower limit);
  - 50Q* ECM-211A at about 800 s (fuel pressure, long cycle);
  - 40L*: SFPLDO at 366 s (drive 90), ECM-6814 (paths 102 / 105), SFPMDB pending, catalyst not complete.
- The 2003-04 builds had their first cold OBD in this run (before round 5 they could not be read), so their faults are not regressions.

**Round 6 (17 Dec): 2003-04 builds.**
- 40L: the filling line is learnt from the ECU PS_W / RL_W (least squares, after 10 s running) for builds without FUPSRL / PIRG. Before, the ECU pressure model ran 1.3x the bench pressure (ECM-6814).
- 40L: a boost overshoot cap on bmax. The 40L ECUs expect less boost per % duty; this removes SFPLDO 6805 and SFPMDB 980A.
- 50Q: the fuel pressure ADC is trimmed on the ECU actual word and dithered between counts. A constant +3 rounding error had been integrated to ECM-211A type 8 at about 800 s.
- drivecycle._rd: flags at odd RAM addresses now read the high byte (B_LRHK 0x30099F.0 had read 0x30099E).
- Cold OBD: all 10 Q/L builds store nothing, have nothing pending, 0 resets. 2005+ references unchanged.
- Open: the catalyst monitor never runs on 40L* and 50QFHJ. 0x304903.0 stays set while SFGBKAT bit 6 is clear (a release bit from the fault manager; what sets it is not found yet).

**Round 6: warm idle (17 Dec).** On builds with MDVERL_W (all 2005+), the idle torque loss is now the ECU own loss torque MDVERL_W, with the hand-over offset decaying over 4 s and rpm limited to 100 rpm/s. _kums is learnt only while rpm and load are steady.

**Final 24-build cold OBD** (obd24c, 0 resets on every build; all 14 2005+ builds complete everything except evap):

| Build | Stored | Not complete |
|---|---|---|
| 50GPHJ / GSHJ / GMHJ / GRHJ / GNHJ | SFPHTRM, SFPNDR | evap |
| 50WRHJ-H8 / H9Z / H10 / Z5 / Z6 | SFPHTRM | evap |
| 50WRHJ-Z8Z | SFPHTRM, path 90 (ECM-951C, parked) | evap |
| 40GPHJ | SFPHTRM, SFPLKVDK (3203 at 3 s, boot; not seen before, under watch) | evap |
| 40GSHJ / 40GMHJ | SFPHTRM | evap |
| 50QGHJ / 50QHHJ | - | - (all complete) |
| 50QKHJ | - | evap |
| 50QFHJ | - | catalyst, evap |
| 40LLHJ / LPHJ / LKMA | - | catalyst |
| 40LRHJ / LNHJ / LISC | - | catalyst, evap |

SFPLLRH is gone from H9Z / H10.

**Project review fixes (17 Dec 2026, evening).**
- Speed density: car/sdport.py and sdportq.py now build the v6.3 (2005+) / v1.2 (2003-04) caves from car/sdcave.py. The output is byte-identical to the review porters on 50GPHJ, Z5, 50QKHJ and 50QFHJ.
- patchcheck:
  - FF now points at the sensorless flex v7.4 page.
  - Without node, the patchers run in headless Chrome (patchcheck/run_patcher_chrome.py; pages with no load()/#drop get their bin through the file input).
  - ff_func.py (retired sensor flex) is removed.
- LA / MapSwitch start-up lock: la_func.boot() turns the cruise main switch on once after boot. With that, RA 12/12 and the aggressive maps work again in la_func / ms_func.
- 2005+ rail pressure sensor (F_AD14 = ADC ch14, 0.5-4.5 V = 50-1000 kPa) is fed from PSOLLND_W, trimmed on PISTND_W and dithered. PISTND now tracks the setpoint and SFPNDR is gone on 50GPHJ.
- Checks: survey 24/24 faults(0), 0 resets. patchcheck SD + FF on 50GPHJ / H10 / Z5 / 50QKHJ / 50QHHJ / 50GSHJ: all OK, 0 resets, no dead hooks.

**20FWHJ branch merged (17 Dec 2026, fast-forward to 8f4c6f5).** See VIRTUAL_CAR_20FWHJ.md. The FD66.4 lock hold is simulation-only and limited to 20FWHJ (Alex: "Merge as is").
- Post-merge checks:
  - survey 24/24 faults(0), 0 resets;
  - s20 186 / s40 26 / s50 31 boots, all 0 resets.
- Cold OBD against the e24b2e8 table:
  - 50GPHJ: SFPHTRM only (SFPNDR gone with the rail pressure feed), evap incomplete;
  - 40GPHJ: SFPHTRM + SFPLKVDK at 3 s, as before, evap incomplete;
  - 50QKHJ: clean, evap incomplete.
- No regression from Engine.dt or the start timing.

**Catalyst readiness on 40L* / 50QFHJ (17 Dec, run finished 17 Dec 21:05).**
- Not the fault manager. The test-group scheduler (40LLHJ 0x9FB0E) grants SFGBKAT bit 6 at once, but the catalyst never asked for it: its operating window (0x8D428) needs NMOT 1440-2160 rpm and RL above curve 0x1A319 (34-40 counts, about 25-30 %).
- On the flat cycle, 60 km/h gave RL 28-32 counts, and 80 / 90 km/h ran above 2160 rpm. The 50QG/QH/QK windows are wider, which is why those builds completed.
- Fix: Vehicle.grade (road grade term), and a 2 % grade on both 60 km/h phases of the obd cycle (cycle timing unchanged).
- 24-build cold OBD (obd24d, 0 resets): catalyst completes on every build. 40LLHJ / 40LPHJ / 40LKMA / 50QGHJ / 50QHHJ complete every monitor; the rest are missing only evap.
- Stored:
  - SFPHTRM on all 2005+ builds;
  - 50WRHJ-Z8Z path 90 (parked);
  - 40GPHJ SFPLKVDK at 3 s;
  - 50QFHJ SFP#102 (ECM-6814).

**Idle and boot plant (20 Dec).**
- MDVERL_W builds, first start: idle rpm follows torque (MIIST - MDVERL_W) from the start flare. There is no settle, offset or rate limit, the ceiling is 1880 rpm and the exit is 1950. This clears 50WRHJ-Z8Z path 90 (ECM-951C): its cat-heating NSTAT is 1790 rpm.
- Filling line from the first crank revolution (KUMS0, LIN0). The steadiness average restarts below 500 rpm. _kums is learnt only while mdot is within 3 % of the MAF and PS_W <= PVDKDS_W. This clears 40GPHJ boot SFPLKVDK and 50QFHJ ECM-6814, with no pull-away SFPLKVDK on 50GPHJ.
- 24-build cold OBD (obd24e + obd18f): 0 resets. Stored: SFPHTRM on all 2005+ builds, nothing else. 50Q* / 40L*: nothing stored. Incomplete: evap only, and 40LL / 40LP / 40LKMA / 50QG / 50QH complete everything.
