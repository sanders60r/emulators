# Denso: survey and next steps (16 Dec 2026, at d0511d9)

A read-only survey: no code changed. Scratch scripts stayed in %TEMP%. Nothing here touches the
immobiliser, CIM start-enable or fuel-cut enable (FFFF520E). Where a step would need them, it says
"depends on immo state, skipped".

## 1. Crank / cam

**Today it runs only on the three 1 MB SH7058 builds (BH10, 1E10, 1B10, ATU-II).** The wheel is in
`sh7058hw.c` (`eng_*`), and `engine.py` drives it through `car.cpu.hw`, which only `dcar.DensoCar` has.
`dcar2a.py` / `sh7254.py` (2 MB) have no crank model: `sh7254.py` says "Not modelled yet: ATU-III
timers". Of ATU-III it models only ATUENR, PSCR0-3, TCNTA and timers E and G.

Proof for the 1 MB builds (I re-ran it at d0511d9, 60-2 wheel, cams as in engine_trace.py):

| Build | Scm_Ne | wheel 750 | wheel 1800 |
|---|---|---|---|
| BH10 | FFFF28F4 | 750.0 | 1800.0 |
| 1E10 | FFFF3C7C | 750.0 | 1800.0 |
| 1B10 | FFFF3C7C | 750.0 | 1800.0 |

The committed running traces (`Denso_Traces\<sw>\running\README.txt`) give 250 / 750 / 2500 =
250.0 / 750.0 / 2500.0 on all three.

**The 2 MB builds (3E10, 13A200, 13T300, SH72543R ATU-III).** I booted each one for 1.5 s, key on and
engine off. All three use the same vector stubs (VBR 0x20000). Each stub loads its real handler into
r4 and jumps to 0x2084C. The ATU-III handlers that do real work (prologue `sts.l pr,@-r15`; every other
ATU vector goes to a shared "unexpected" path) are:

| Unit | Vector | Handler | Set-up at key-on (value) | Likely role |
|---|---|---|---|---|
| Timer A TIA0 | 152 ICIA0 | 0x27406 | TIOR1A=3D, TIOR2A=3F, NCRA0=6, TIERA=06 (ICIA0 not enabled yet) | crank input (timer B takes its edges from it) |
| Timer A TIA1/TIA2 | 153 / 156 | 0x27424 / 0x27444 | NCRA1/2=6, TIERA bits 1-2 on | cam 1 / cam 2 captures (ICRA1/2 FFFFF22C/230) |
| Timer A | — | — | TCNTA FFFFF220 (32-bit, already modelled), TSRA FFFFF208 polled and cleared | tooth time base |
| Timer B | 169 CMIB1, 172 CMIB6 (173 ICIB0 is a stub) | 0x27482 / 0x274A0 | TCRB=1, TIORB=68, TIERB=04, TCNTB1 read, TCNTB3=1000 | edge-interval measurement and multiplied angle clock (the ATU-II ch10 AGCK equivalent) |
| Timer C1 | 184 IMIC10 | 0x274E2 | TCRC1=15, TIORC1=4441, TSRC1 polled | one capture or compare channel (cam or a pulse input, to check) |
| Timer F9 / F13 | 321 ICIF9, 325 ICIF13 | 0x27D92 / 0x27DCC | TCRF9/13=31, TIERF=1, ICR reads at +4/+C/+10/+18 | pulse-period inputs (possibly vehicle or wheel speed; not crank) |
| Timer D0-D3 | (TIERD=0 at key-on) | — | TIOR1D/2D set, TCRD=4511 | angle-based injection/ignition outputs: depends on immo state, skipped |

All of this is from the register log and the handler table. The crank/cam split between TIA0, TIA1 and
TIA2 is a hypothesis: confirm it by reading handlers 0x27406 / 0x27424 / 0x27444 / 0x27482 and
SH7254R manual §ATU-III timers A and B (`denso/docs/SH7254R_Group_Users_Manual_Hardware.pdf`).

What the 2 MB path is missing compared with the 1 MB path:
1. Timer A input captures TIA0-TIA5: ICRA0-5 latched from TCNTA, TSRA flags, TIERA, the noise
   canceller (NCRA), and vectors 152-164 in `sh7254.VEC_IPR` (they are not there yet).
2. Timer B: TCNTB0 / ICRB0 / OCRB0 edge interval on the TIA0 edge, the multiplier and TCNTB1-6
   counters, CMIB0/1/6 and ICIB0. This is the hard part, like ch10 AGCK on the SH7058.
3. Timer C1 and F9/F13 captures, only if the handlers show cam or speed on them.
4. A wheel driver for the Python bus: edges scheduled into `Chip.run`'s `until()` the way timer G does
   it, and `engine.py` with a 2 MB branch (or an `engine2a.py`) using the same `wheel/route/rpm` face.
5. `engine_trace.py` keys a2 / e3 / t3 (IMG2A in adc_trace.py), with NE = 3E10 FFF8990C,
   13A200 / 13T300 FFF885E4 (Scm_Ne in the logging files, OBD-proven).

Proof of done: Scm_Ne equals the wheel at 250 / 750 / 2500 rpm on all three, and 010C answers the
same speed. Estimated effort: 1.5-2 working sessions (timer B is about half of it), all in Python
(`sh7254.py`). The C core needs nothing. Performance should be fine: 2500 rpm is about 2.4 k edge
interrupts per second.

## 2. Logging RAM: target boost, injection time, knock retard

Sources: `Denso_Disasm\out\denso_lookup_ram_2026-12-16.csv` (map inputs and outputs by build) and
`ram_for_logging_2026-12-16.csv` (only the 1 MB builds have names there: BH10 49, 1E10 48, 1B10 43).
None of the three is in `Denso_Logging_Library` for any build yet. DENSO_NAMES.md "Not found yet" says
VIDA DIDs exist (Sch_TgtBoostPres, Skc_KcsR_cyl1..6) but are not straight RAM copies.

**Method A, DID handler trace** (best for target boost and knock): ask the DID in the emulator, log the
RAM its handler reads (as was done for the OBD PIDs), then hold that RAM at three values and fit the
DID answer. That gives the address and the scaling in one step. It works key-on, engine off.
**Method B, map-output trace**: put a distinct sentinel in the map's cells (in the emulator's flash copy
only), run, and find the RAM that takes the value. Then follow it downstream (min/max with the other
limiters) to the final value. **Method C, input sweep**: ramp the sensor (adc_trace.py) or, once 2 MB
crank exists, the rpm, and see which candidate moves along the map's axis.

| Quantity | Build | Candidate RAM (from lookups) | Prove by | In logging files |
|---|---|---|---|---|
| Target boost | 1E10 / 1B10 | MCH_MAXBOOSTPRES_PRATEN out FFFF6760 / FFFF675C; MAXBOOSTPRES_AVAILBSTG out (1B10 FFFF6734/6760); TGTBOOSTPRES_LPTAU x-in FFFF43C4 (1E10); TGTBOOSTPRES_DPTHR out FFFF6894 (1E10) | A on Sch_TgtBoostPres DID, then B on MAXBOOSTPRES maps | no |
| Target boost | 3E10 | MAXBOOSTPRES_PRATEN out FFF8F41C; "Boost Limiter by APS" out FFF8F3F8/3FC | A, then B | no |
| Target boost | 13A200 | PRATEN out FFF8E104; APS limiter out FFF8E0E0/0E4; "Boost Pressure Limiter 9x10" out FFF903A4/3A8/3B0 (x-in = Scm_Ne FFF885E4) | A, then B | no |
| Target boost | 13T300 | PRATEN out FFF8E1A0; APS limiter out FFF8E17C/180; limiter 9x10 out FFF90490/494/49C | A, then B | no |
| Target boost | BH10 | n/a (NA V8) | — | — |
| Knock retard | 1E10 / 1B10 | MKC_CLOSLP_RETARDSTEP / ADVANSTEP out FFFF892C/8938 (1B10 -4) are step sizes; the per-cylinder accumulator is the RAM the code after lookup calls 0xF2636 / 0xF2648 adds into | A on Skc_KcsR_cyl1..6; also hold the candidate and watch 010E timing advance (OBD-proven channel) | no |
| Knock retard | 3E10 / 13A200 / 13T300 | RETARDSTEP out FFF92260/226C/2270 · FFF90F48 · FFF91034/1040/1044; accumulator downstream of calls 0xC9E40/0xC9E5E (3E10), 0xCA51E (13A200) | as above | no |
| Knock retard | BH10 | tables unnamed (BH10 map NxM @addr): find them through the Skc DID handler | A | no |
| Injection time | 1E10 / 1B10 | MFI_BASEINJ_NELOADCMP out FFFF7AA8/7AA4, MFI_INJDEADT_VPTERM out FFFF7994/7990, OUTINJMG_CYLCMPSTA out FFFF84D0/84F0: inputs to the final time, not the time | B on the deadtime/base maps, then follow to the value that is written into the injector compare channel | no |
| Injection time | 2 MB, BH10 | no named injection-time lookups; the final value goes to timer D (2 MB) / ATU-II ch 1-2 (1 MB) | Static path: B and code reading. Watching it reach the output compare needs injection running: depends on immo state, skipped | no |

**Scm_BoostPres_Raw (AN23 on the 2 MB builds):** the addresses are confirmed: 3E10 **0xFFF8CE00**,
13A200 **0xFFF8BAE4**, 13T300 **0xFFF8BB14** (`denso_adc_names_2026-12-16.csv`; the conversion equals
the 1E10's AN14 at every voltage compared). **This differs from the brief: the channel is already in
both logging files (curated and full) of all three builds**, at exactly these addresses, carried there
by DID 033E with a [check] tag. Antler's copies in `Antler\LoggingLibrary\Denso\` have it too. What is
left: add the A/D sweep as a second proof in the three `*_evidence.csv` files, and decide whether that
drops the [check].

## 3. Map naming by sensor sweep

How boost pressure was named: `adc_trace.py` runs from power-on with the key on and the engine off.
In the const pass each channel is held at its own count. In the ramp pass one channel at a time goes
10 % → 90 % → 10 % over 3 s, with RAM sampled every 20 ms. A RAM word "follows" a channel at
correlation ≥ 0.97 within 0-300 ms of lag, and its linear fit or 5-point curve is its conversion. On
the 3E10, FFF8CE00 follows AN23, and its conversion matches the 1E10's named Scm_BoostPres_Raw (AN14)
at every compared voltage. That carries the name over. The lookup CSV then names every map axis that
uses that RAM.

Next sweeps, by maps fed (followers × lookup inputs, 1-hop):
- **BH10**: AN2 (51 unnamed maps; its followers include AirCharge, so likely MAF or load),
  AN29 (42) and AN31 (48), the two throttle-angle/air-charge channels per bank. Matching their curves
  to the 1E10's named AN2 / AN31 would name about 140 BH10 maps. AN8 (throttle, 1 map). Smaller ones:
  AN4/AN16 (pedal), AN13 (battery), AN21 (fuel pressure / ECM temperature).
- **3E10 / 13A200 / 13T300**: AN4 (23 unnamed; manifold pressure / air charge), AN2 (6, intake air
  temperature), AN14 (6, battery), AN25 (5, ambient), AN5 (2, no name yet), AN0 / AN12 / AN13 /
  AN17 / AN18 / AN23 (1 each).
- **Not ADC**: an rpm sweep with the wheel. It works on BH10 now (Scm_Ne FFFF28F4: names every map
  with an Ne axis) and on the 2 MB builds after step 1. A pedal sweep (AN4/AN16) would name the
  "by APS" boost limiter axis. Port pins (PG8 and the others in dcar2a `--pin`) for switch inputs.

## 4. The 260-channel cap (2 MB all-channels log): where it goes

- The Denso P3 log uses `UDSLoggerImpl` (`Antler\Logger\src\Logger.cpp:271`, chosen at :678 for
  CarPlatform::P3). It packs channels into identifiers from F300 up (120 bytes, 30 channels each) and
  **has no limit on how many identifiers it uses**. The ECU refuses past F31D.
- The cap goes in **`startLogging()` (`Antler\Antler\src\main.cpp:5873`)**, right after the `selected`
  vector is built (the `if (selected.empty())` check, ~line 5915). It applies when the platform is P3 and
  the loaded file is a 3E10 / 13A200 / 13T300 one (from `g_selectedXml`'s `Denso/<code>/` path, or
  `densoBuildCode`, main.cpp:1480). Keep the first 260 in list order and clear the rest from
  `sinkIndex`. A guard in `UDSLoggerImpl::getFittingDidIndex` (a 30-identifier limit) could back it up.
- Message (in `g_logCheckNote`, so the log still starts):
  "Logging the first 260 of the N channels ticked. This Denso ECU takes at most 30 logging identifiers
  (about 260 channels), so the other N-260 are left out. Untick some to choose which ones are logged."
- Count channels after the 4-byte split: unaligned 4-byte channels become two 2-byte halves.

## 5. Differences from the brief and other flags

- Scm_BoostPres_Raw is **already in** the 2 MB logging files (§2). It is not waiting to be added.
- All six builds boot at d0511d9. The 2 MB builds ran 1.5 s with no unknown opcodes and no callback
  errors, and the CMT 1 ms tick was running. The 1 MB crank checks pass (§1). `sh2acore.dll` was not
  rebuilt in d0511d9 (only `sh2core.dll`); the 2 MB path does not use the new crank code.
- `periph.py` (the Python reference) has the clock fixes but not the new inputs (as the commit says).
  `sh7254.py` assumes PCLK 40 MHz from the CMT tick: re-check it against the 2 MB CAN bit timing, the
  way the SH7058's 20 MHz was proven.
- The uncommitted files in `car\` were left alone.
