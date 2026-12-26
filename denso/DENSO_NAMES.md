# Denso RAM variable names (1E10 SI6T, BH10 V8)

Built 16 Dec 2026 for the Denso logging files (master: `D:\Foundation\Denso_Logging_Library`, see its
README.md for the method). Every address below was logged through Antler (2C 02 F3xx / 22 F3xx) against
the emulated ECU and compared byte for byte with RAM. **Nothing has been on a car yet.**

Evidence: **OBD xx** = the mode 01 PID handler reads the variable, and holding it at test values gave
the scaling. **DID xxxx = symbol** = VIDA's scripts name that DID, VIDA's Denso tables give the symbol of the
one identifier with the answer's size, and the sentinel test proved the DID answer is a copy of these RAM
bytes. [check] = weaker (one source, ambiguous name, or scaling that did not fit cleanly).

Scaling: shown value = x * factor + offset (x = the float, or the unsigned integer). Fuel trims are stored
as factors (1.0 = none) and shown as (x - 1) * 100 %.

## 1E10 (SI6T_1E10_034_10w48_EU_AUT, P3, 7E0)

| Name | RAM | Type | Scaling | Unit | Meaning | Evidence |
|---|---|---|---|---|---|---|
| Scm_Ne | FFFF3C7C | float |  | rpm | Engine speed | OBD 0C; DID DA48 = Scm_Ne |
| Scm_Ga | FFFF6A68 | float |  | g/s | Intake air flow (MAF) | OBD 10; DID D994 = Scm_Ga |
| Scm_BoostPres_Raw | FFFF4BF8 | u16 | x*500/65536 | kPa | Boost pressure before the throttle, absolute [check] | DID 033E = Scm_BoostPres_Raw (own variant 30785013 AA) |
| Ssf_Trq_TrqReqTot | FFFF4452 | u16 | x*1024/65536-512 | Nm | Total torque request [check] | DID DAAC = Ssf_Trq_TrqReqTot (own variant) |
| AirCharge | FFFF6BF4 | float |  | g/rev | Air charge per revolution (abs load % = x * 56.1) [check] | OBD 43; value held at test points, answer fitted (abs load = x*56.1); DID D964 copies it; symbol likely Scm_MapMaf_Load |
| CalcLoad | FFFF4B28 | u8 | x*0.392157 | % | Calculated load (OBD) | OBD 04 |
| Scm_InManiPres_Raw | FFFF4C0E | u16 | x*0.00762939 | kPa | Manifold (boost) pressure, absolute | OBD 0B; DID DA47 = Scm_InManiPres_Raw (x*500/65536) |
| Scm_AtmoPres_Raw | FFFF426C | float |  | kPa | Barometric pressure | OBD 33; DID D9A4 = Scm_AtmoPres_Raw |
| Scm_InAirTemp_Raw | FFFF4C2B | u8 | x*0.625-40 | C | Intake air temperature | OBD 0F; DID D998 = Scm_InAirTemp_Raw (x*0.625-40) |
| BoostAirTemp | FFFF4C33 | u8 | x*0.625-40 | C | Charge air temperature after intercooler [check] | DID 0341 = Scm_BoostTemp_Raw or Scm_InAirTemp_Raw (both x*0.625-40) |
| Scm_ClntTemp_Raw | FFFF4C60 | u8 | x*0.625-40 | C | Coolant temperature | OBD 05; DID D99B = Scm_ClntTemp_Raw (x*0.625-40) |
| Scm_FuelRailTemp | FFFF4C68 | u8 | x*1-40 | C | Fuel rail temperature | DID D99C = Scm_FuelRailTemp (x-40) |
| Scm_ECMTemp_Raw | FFFF4CD7 | u8 | x*0.625-40 | C | ECM temperature | DID D9B8 = Scm_ECMTemp_Raw (x*0.625-40) |
| Scm_AmbiTemp_Raw | FFFF42A8 | float |  | C | Ambient air temperature | OBD 46; DID D9B5 = Scm_AmbiTemp_Raw |
| CatTemp | FFFF7248 | float |  | C | Catalyst temperature B1S1 (model) | OBD 3C |
| Ssa_Esa | FFFF8F50 | float |  | deg | Target ignition angle | DID 12DF = Ssa_Esa |
| IgnTiming | FFFF8FE8 | float |  | deg | Ignition timing advance (as OBD reports it) | OBD 0E |
| Svt_ActAng_A | FFFF4398 | float |  | degCA | Intake VVT actual angle | DID 0330 = Svt_ActAng_A |
| Svt_TrgAng | FFFF43A4 | float |  | degCA | Intake VVT target angle | DID D982 = Svt_TrgAng |
| Svt_ActCamPos_A | FFFF4384 | float |  | degCA | Intake VVT actual cam position | DID D97C = Svt_ActCamPos_A |
| Svt_BasCamPos_A | FFFF4388 | float |  | degCA | Intake VVT base cam position (adaption) | DID D97F = Svt_BasCamPos_A |
| Svt_OCVCrnt_A | FFFF43B8 | float |  | mA | Intake VVT oil control valve current | DID D91C = Svt_OCVCrnt_A |
| Swg_DutyOut | FFFF43EC | float |  | % | Turbo control valve (wastegate) output duty | DID D9ED = Swg_DutyOut |
| Yon_AirByVlv_On | FFFF4476 | u8 |  |  | Air bypass (diverter) valve output | DID D9EE = Yon_AirByVlv_On |
| Sfi_LnrAFCmp_bank1 | FFFF807C | float | x*100-100 | % | Short term fuel trim (A/F feedback) | OBD 06; DID D936 = Sfi_LnrAFCmp_bank1 |
| Sfi_LnrAFAdp_bank1 | FFFF50C0 | float | x*100-100 | % | Long term fuel trim (A/F adaption) | OBD 07; DID D938 = Sfi_LnrAFAdp_bank1 |
| Lambda_B1S1 | FFFF9AD4 | float |  | lambda | Wideband lambda B1S1 | OBD 34 |
| O2Current_B1S1 | FFFF9AC0 | float |  | mA | Wideband sensor current B1S1 | OBD 34 |
| LambdaTarget | FFFF8004 | float |  | lambda | Commanded lambda | OBD 44 |
| O2Volt_B1S2 | FFFF4CC8 | float |  | V | Rear O2 sensor voltage B1S2 | OBD 15 |
| O2Trim_Rear | FFFF7E70 | float | x*100-100 | % | Long term secondary O2 trim | OBD 56 |
| Throttle | FFFF4B2A | u8 | x*0.392157 | % | Throttle position (OBD absolute) | OBD 11 |
| ThrottleRel | FFFF70FC | float |  | % | Relative throttle position | OBD 45 |
| ThrottleCmd | FFFF4218 | float |  | % | Commanded throttle actuator | OBD 4C |
| Sch_ThrOpenAngl | FFFF68B8 | float |  | % | Throttle opening angle (target) | DID DA69 = Sch_ThrOpenAngl |
| Scm_Acc_Pts1 | FFFF4CB0 | u16 | x*0.1 | % | Accelerator pedal sensor 1 | OBD 49; DID D9AC = Scm_Acc_Pts1 (x*0.1) |
| Scm_Acc_Pts2 | FFFF4CB4 | u16 | x*0.1 | % | Accelerator pedal sensor 2 | OBD 4A |
| Scm_Batt_Volt | FFFF4BC0 | u16 | x*0.000305176 | V | Battery voltage | OBD 42; DID 120D = Scm_Batt_Volt (x*20/65536) |
| VehicleSpeed | FFFF4F80 | u16 | x*0.01 | km/h | Vehicle speed | OBD 0D |
| Scm_Gear_Pts | FFFF4DB4 | u8 |  |  | Gear position | DID DA40 = Scm_Gear_Pts |
| FuelPres | FFFF42BC | float |  | kPa | Fuel pressure, absolute (gauge = x - baro) | OBD 0A |
| Son_FuelPump_Duty | FFFF8994 | float |  | % | Fuel pump duty | DID D949 = Son_FuelPump_Duty |
| PurgeDuty | FFFF4360 | float | x*100 | % | Commanded EVAP purge | OBD 2E |
| Scm_TrqCalcMdl_Load | FFFF42E4 | float |  |  | Calculated load from torque monitor (sub CPU) | DID DAAD = Scm_TrqCalcMdl_Load |
| RunTime | FFFF4B2C | u32 | x*0.064 | s | Time since start | OBD 1F |
| Sbd_MISF_TotalCatC | FFFFA08C | u16 |  |  | Misfires, catalyst-damage counter | DID DA03 = Sbd_MISF_TotalCatC |
| Sbd_MISF_TotalEMC | FFFFA08E | u16 |  |  | Misfires, emission counter | DID DA04 = Sbd_MISF_TotalEMC |
| Sbd_MISF_EMFaltC0 | FFFFA09C | u16 |  |  | Misfire counter cylinder 1 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |
| Sbd_MISF_EMFaltC1 | FFFFA09E | u16 |  |  | Misfire counter cylinder 2 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |
| Sbd_MISF_EMFaltC2 | FFFFA0A0 | u16 |  |  | Misfire counter cylinder 3 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |
| Sbd_MISF_EMFaltC3 | FFFFA0A2 | u16 |  |  | Misfire counter cylinder 4 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |
| Sbd_MISF_EMFaltC4 | FFFFA0A4 | u16 |  |  | Misfire counter cylinder 5 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |
| Sbd_MISF_EMFaltC5 | FFFFA0A6 | u16 |  |  | Misfire counter cylinder 6 (emission) | DID DAB6 = Sbd_MISF_EMFaltC0..5 (6 x 16 bit, in order) |

## BH10 (BH10_001_07w33_US_BASE, Denso V8, P2_UDS 18DA10F1)

| Name | RAM | Type | Scaling | Unit | Meaning | Evidence |
|---|---|---|---|---|---|---|
| Scm_Ne | FFFF28F4 | float |  | rpm | Engine speed | OBD 0C; DID DA48 = Scm_Ne |
| Scm_Ga | FFFF582C | float |  | g/s | Intake air flow (MAF) | OBD 10; DID D994 = Scm_Ga |
| AirCharge | FFFF5884 | float |  | g/rev | Air charge per revolution (abs load % = x * 38.4) [check] | OBD 43 |
| Scm_InManiPres_Raw | FFFF43AE | u16 | x*0.00762939 | kPa | Manifold pressure, absolute [check] | DID DA47 = Scm_InManiPres_Raw (x*500/65536) |
| Scm_AtmoPres_Raw | FFFF43D6 | u8 | x*0.5 | kPa | Barometric pressure | OBD 33; DID D9A4 = Scm_AtmoPres_Raw (x*128/256) |
| Scm_InAirTemp_Raw | FFFF43B7 | u8 | x*0.625-40 | C | Intake air temperature | OBD 0F; DID D998 = Scm_InAirTemp_Raw (x*0.625-40) |
| Scm_ClntTemp_Raw | FFFF43C0 | u8 | x*0.625-40 | C | Coolant temperature | OBD 05; DID D99B = Scm_ClntTemp_Raw (x*0.625-40) |
| Scm_FuelRailTemp | FFFF43C2 | u8 | x*1-40 | C | Fuel rail temperature | DID D99C = Scm_FuelRailTemp (x-40) |
| Scm_ECMTemp_Raw | FFFF440B | u8 | x*0.625-40 | C | ECM temperature | DID D9B8 = Scm_ECMTemp_Raw (x*0.625-40) |
| Scm_AmbiTemp_Raw | FFFF4402 | u8 | x*0.5-40 | C | Ambient air temperature | OBD 46; DID D9B5 = Scm_AmbiTemp_Raw (x*128/256-40) |
| CatTemp_B1 | FFFF58FC | float |  | C | Catalyst temperature sensor 1 (model) | OBD 3C/3D |
| CatTemp_B1S2 | FFFF5908 | float |  | C | Catalyst temperature sensor 2 (model) | OBD 3E/3F |
| Ssa_Esa | FFFF5AB0 | float |  | deg | Target ignition angle | DID 12DF = Ssa_Esa |
| IgnTiming | FFFF9E50 | float |  | deg | Ignition timing advance (as OBD reports it) | OBD 0E |
| Svt_ActAng_B | FFFF5B6C | float |  | degCA | Intake VVT actual angle bank 1 | DID 12E1 = Svt_ActAng_B (Bank 1) |
| Svt_ActAng_A | FFFF5B64 | float |  | degCA | Intake VVT actual angle bank 2 | DID 12E0 = Svt_ActAng_A (Bank 2) |
| Svt_TrgAng | FFFF5B84 | float |  | degCA | Intake VVT target angle | DID D982 = Svt_TrgAng |
| Sve_ActAng_B | FFFF5B44 | float |  | degCA | Exhaust VVT actual angle bank 1 | DID D973 = Sve_ActAng_B (Bank 1) |
| Sve_ActAng_A | FFFF5B3C | float |  | degCA | Exhaust VVT actual angle bank 2 | DID D972 = Sve_ActAng_A (Bank 2) |
| Sve_TrgAng | FFFF5B58 | float |  | degCA | Exhaust VVT target angle [check] | DID D974 = Sve_TrgAng or Svt_TrgAng_Base; script name: exhaust nominal value |
| Svt_OCVCrnt_B | FFFFA674 | float |  | mA | Intake VVT oil control valve current bank 1 | DID D91D = Svt_OCVCrnt_B |
| Sve_OCVCrnt_A | FFFFA30C | float |  | mA | Exhaust VVT oil control valve current bank 2 | DID D921 = Sve_OCVCrnt_A |
| Sfi_LnrAFCmp_B | FFFF5964 | float | x*100-100 | % | Short term fuel trim bank 1 | OBD 06; DID D936 = Sfi_LnrAFCmp_B (Bank 1) |
| Sfi_LnrAFCmp_A | FFFF5960 | float | x*100-100 | % | Short term fuel trim bank 2 | OBD 08; DID D935 = Sfi_LnrAFCmp_A (Bank 2) |
| Sfi_LnrAFAdp_B | FFFF4A84 | float | x*100-100 | % | Long term fuel trim bank 1 | OBD 07; DID D938 = Sfi_LnrAFAdp_B (Bank 1) |
| Sfi_LnrAFAdp_A | FFFF4A80 | float | x*100-100 | % | Long term fuel trim bank 2 | OBD 09; DID D937 = Sfi_LnrAFAdp_A (Bank 2) |
| Lambda_B1S1 | FFFF51A4 | float |  | lambda | Wideband lambda bank 1 | OBD 34 |
| SiUH_Lmbda_A | FFFF51A0 | float |  | lambda | Wideband lambda bank 2 | OBD 38; DID 12DB = SiUH_Lmbda_A (Lambda Bank 2) |
| O2Current_B1 | FFFF286C | float |  | mA | Wideband sensor current bank 1 | OBD 34 |
| O2Current_B2 | FFFF2868 | float |  | mA | Wideband sensor current bank 2 | OBD 38 |
| LambdaTarget | FFFF59AC | float |  | lambda | Commanded lambda | OBD 44 |
| O2Volt_B1S2 | FFFF43FA | u16 | x*0.00488281 | V | Rear O2 sensor voltage bank 1 | OBD 15 |
| O2Volt_B2S2 | FFFF43F8 | u16 | x*0.00488281 | V | Rear O2 sensor voltage bank 2 | OBD 19 |
| Throttle | FFFFAFF2 | u16 | x*0.03638-0.26 | % | Throttle position (OBD absolute) [check] | OBD 11 |
| ThrottleB | FFFFAFF4 | u16 | x*0.03638-0.26 | % | Throttle position B (OBD) [check] | OBD 47 |
| ThrottleRel | FFFF5808 | float |  | % | Relative throttle position | OBD 45 |
| Scm_EfThrAngl | FFFF5800 | float |  | % | Effective throttle angle | DID D9AF = Scm_EfThrAngl |
| Sch_ThrOpenAngl | FFFF72C8 | float |  | % | Throttle opening angle (target) | DID 12F9 = Sch_ThrOpenAngl |
| Scm_Acc_Pts1 | FFFF43EC | u16 | x*0.1 | % | Accelerator pedal sensor 1 | OBD 49; DID D9AC = Scm_Acc_Pts1 (x*0.1) |
| Scm_Acc_Pts2 | FFFF43F0 | u16 | x*0.1 | % | Accelerator pedal sensor 2 | DID D9AD = Scm_Acc_Pts2 (x*0.1) |
| Scm_Batt_Volt | FFFF4394 | u16 | x*0.000305176 | V | Battery voltage | OBD 42; DID 120D = Scm_Batt_Volt (x*20/65536) |
| VehicleSpeed | FFFF4538 | u16 | x*0.01 | km/h | Vehicle speed | OBD 0D |
| Scm_Gear_Pts | FFFF4488 | u8 |  |  | Gear position | DID 12E2 = Scm_Gear_Pts |
| FuelPres | FFFF5828 | float |  | kPa | Fuel pressure | OBD 0A; value held at test points, answer fitted; script DID D9C3 (fuel pressure) copies it |
| Son_FuelPump_Duty | FFFF5A6C | float |  | % | Fuel pump duty | DID D949 = Son_FuelPump_Duty |
| Spu_Purge_DutyOut | FFFF5A98 | float | x*100 | % | EVAP purge duty | OBD 2E; DID D959 = Spu_Purge_DutyOut |
| FuelLevel | FFFF4424 | float |  | % | Fuel tank level | OBD 2F |
| RunTime | FFFF57E4 | float | x*0.001 | s | Time since start | OBD 1F |
| Rbd_MISF_TotalCatC | FFFFA870 | u16 |  |  | Misfires, catalyst-damage counter | DID DA03 = Rbd_MISF_TotalCatC |

## 1B10 (V_E6T30_50_1B10, SI6T, P3, 7E0)

Image: the WinOLS export made whole with the 1E10's first 16 KB (`denso/convert_1b10.py`; the
export's identifier fields are blank, so the ECU answers F194 and nothing else of note). Sentinel test:
307 DIDs are straight RAM copies (302 of them on the 1E10 too). The curated file carries the 1E10's
DID-proven channels to the address the same DID copies here (37 channels; most RAM moved by a few
bytes, e.g. Scm_Ga FFFF6A68 -> FFFF6A64, Scm_BoostPres_Raw FFFF4BF8 -> FFFF4BF4); the 1E10's OBD-only
channels are added where an OBD test proves them: 13 (`spec.B1_OBD`), at the address the
disassembly's code match gives (`Denso_Disasm\out\ram_for_logging_2026-12-16.csv`). The test held the
same three values at the 1E10 and the 1B10 address on the two emulated ECUs and asked the PID; the
answers are equal on both and different for each value. The same test proves 8 of the carried
channels (`spec.B1_OBD_PROVEN`: no [check]); the other carried ones stay [check]. Not proven, left
out: Lambda_B1S1 (PID 34 does not follow it on the 1B10), O2Trim_Rear (no PID 56), ThrottleCmd (no
code match). 50 curated, 414 all channels. Cable test: Antler logged the 50 channels, 367 rows, every
value equal to the ECU's RAM (tap). Built by `build.py b1` (`CARRY` in build.py); the channel list
with addresses is in its evidence CSV.

## 13A200, 3E10, 13T300 (the 2 MB SI6T: SH72543R, P3, 7E0)

Emulator `denso/dcar2a.py` on `denso/sh7254.py` (ignition on pin PG8; 3E10 and 13T300 have the boot
erased and start at the application entry in the header at 0x1FFEF8). `didall2a.py` scans every
22 xxxx; `didsent2a.py` is the sentinel test (sentinel bytes below 0x80, because some handlers answer
a stand-in for a value with the top bit set; holds every 0.01 ms; the handler's own copy buffers are
left out): 422 / 425 / 427 DIDs are straight RAM copies. The curated file carries the 1E10's
DID-proven channels to the address the same DID copies here (`CARRY`). `obd2a.py --at` proves OBD
channels at known addresses as for the 1B10 (same three values held on the 1E10 and here): 9 each
(rpm, MAF, MAP, baro, intake air, coolant, ambient, LTFT, battery). 33 curated, 645 / 646 / 650 all
channels.

These ECUs accept at most 30 dynamic identifiers (F300-F31D; F31E and up: 7F 2C 31) of at most
about 40 bytes, and refuse a 4-byte entry that is not 4-aligned (7F 2C 31): `build.py` splits such
fields into 2-byte halves, and the all-channels file says to tick fewer than about 260 channels.
`ecu2a.py` sends multi-frame requests with the ECU's STmin (10 ms). Cable tests: Detect picks the
built-in file on each; the curated log and the all-channels file in three parts were logged by Antler,
every value equal to the ECU's RAM (tap).

## Refresh with each ECU's own VIDA variant (16 Dec 2026)

The names above came from VIDA's later variants (SI6T 2848, CV8 2435). Each software's own variant was
then checked too (1E10: 30785013 AA, VIDA 1503; BH10: 31219685 AA, VIDA 1699; both read back by Detect
as F1A2 / F110):
- 1E10: the own variant names 47 DIDs uniquely, the later one 44; all 44 agree (only renamed prefixes,
  e.g. Sbd_ -> Rbd_). The 3 new ones: 033E Scm_BoostPres_Raw and DAAC Ssf_Trq_TrqReqTot (both added
  to the curated file, [check]) and D9C4 (adaptation arrays, all-channels file).
- BH10: the own variant gives plain-English names ("Engine speed") instead of Denso identifiers, so
  the later variant's identifiers are kept; it agrees on the meaning of the 44 DIDs both name and
  adds 9 (throttle sensor 1 voltage, fuel rail temperature, HEGO voltages, brake pedal, misfire totals,
  misfire bins).
- The all-channels files now name a channel by its Denso identifier wherever VIDA gives exactly one
  (1E10: 65 named of 405, BH10: 59 of 350); the rest stay `DID_xxxx`. All extra channels are [check].
Tools: `vida_addvar.py`, `vsjoin_own.py`, `vsname_own.py`, `uniq.py <w> <variant>`, `uniq_merge.py`.

## Map-lookup outputs (16 Dec 2026, later)

`names/lookups_live.py` runs each build with the engine turning and all analog inputs swept and
checks every lookup call the static analysis found (`Denso_Disasm\out\lookups_<build>.csv`): an
output is proven when the call ran and the store right after it wrote the RAM word. Proven: 1E10
368 / 418, 1B10 360 / 405, BH10 505 / 655, 13A200 457 / 494, 3E10 445 / 479, 13T300 461 / 494 (the
rest: the call did not run in this sweep, or the word is written elsewhere too).
`names/lookup_channels.py` (called by `build.py`) puts them in the logging files: all in the
all-channels files, up to 40 named boost / knock / ignition / load-limit / lambda / torque ones in
the curated files. Each build's results are kept in `Denso_Disasm\out\live\live_<key>.json`.

What this adds for boost and knock: the boost limits (MCH_MAXBOOSTPRES_PRATEN_D / PRATET_D,
"Boost Limiter by APS", "Boost Pressure Limiter"), the target-boost threshold and filter
(MCH_TGTBOOSTPRES_DPTHR_D, TCH_TGTBOOSTPRES_LPTAU_D), the load limit (MCH_TRGLOADLIM_PRESLMT_D),
the knock-control steps and limits (MKC_CLOSLP_ADVANSTEP_D / RETARDSTEP_D, MKC_JUDGE_*, TTH_KNOCKLMT_*).
Target boost itself and the per-cylinder knock retard are computed from these, not looked up, so
they stay under "Not found yet".

`names/map_names.py` names unnamed tables by their sweep response: the (input -> output) points of
an unnamed lookup against those of the named tables in the other builds, on the input values both
runs reached (curves also between close points), unique name only. Self-test: 28 of 28 named
tables found again under their own name. New names: TIS_CLOSLP_NETRIGOFF_D on 13A200, 3E10 and
13T300; none on BH10. The method is sound but the sweep rarely drives two builds to the same input
values with the output changing, so it names little. Next step if more names are wanted: call each
lookup directly in the emulator on a fixed grid of input values (same grid on every build), which
removes that limit. Done: see the next section (grid.py).

## Fixed-grid lookup calls and nine more 2 MB channels (16 Dec 2026, evening)

`names/grid.py` replaces the sweep comparison of `map_names.py` for naming tables. Each build is
booted (key on, 1.5 s), the CPU is stopped, and every table's own lookup routine is called directly
with the same inputs on all six builds: curves on 128 values from -40 to 8000, maps on 64 x 64 of
them. The registers are set as the code sets them before its calls (1E10 / 1B10 / BH10: r4 = the
record; 2 MB: r4 / r5 / r6 = the axis and data descriptors, which follow each other 16 bytes apart;
inputs fr4 / fr5; learnt from register logs at the routine entries). The return address is a stop
address; the CPU runs alone to it (no interrupts, no peripherals; `sh_run_until`, now also in
`sh2core.c`), fr0 is the result, and the CPU state and the stack bytes below r15 are put back. A table
takes a name when 97 % of its grid points equal those of a named table of another build (within
0.05 %) and no other name agrees. Self-test: 141 of 142 named tables of 1B10 and the 2 MB builds found
again under their own name (the miss: 1B10 TCH_THROPENTOTAL_ACCELOP_D has the same content as the
1E10's TIS_START_CNVTHR_D). New names: 13A200 87, 3E10 89, 13T300 92, BH10 9 (the sweep method: 1 / 1 /
1 / 0); with a proven output, i.e. a logging channel: 57 / 59 / 62 / 7. Most come from the 1E10
(DAMOS); calibrations that differ (the 13A200 image is a tune, BH10 is another engine) do not match,
so tables changed by a tune keep their address names. Results: `map_names_<key>.json` and
`grid_<key>.json` (every table's grid response) in the scratch folder.

`names/prove2a.py`: the 2 MB curated files lacked 20 of the 1E10's channels because their OBD / DID
handlers answer from a copy a task made earlier (no handler read points at the variable, and the DID
sentinel test finds no straight copy). With the emulated engine turning (1500 rpm, atu3 wheel; key-on
values are mostly defaults), every RAM word the code reads is a candidate, ordered by data flow (read
just before a write to a word the handler reads), by whether its value fits the present answer, and
by nearness to channels already proven. A candidate is the channel when three values held there give
the same three answers as the same values held at the 1E10's address. For an integer 1E10 channel
the 2 MB word is tried as a float in physical units first; last, for an OBD PID, the answer's own
byte(s). A held value that stops the code is caught (no answer) and the ECU booted again.

Proven on all three 2 MB builds (addresses in the library README and the evidence CSVs): CalcLoad,
IgnTiming, CatTemp, LambdaTarget, Throttle, ThrottleCmd, VehicleSpeed, PurgeDuty, Son_FuelPump_Duty.
Same types and scaling as on the 1E10; CalcLoad and Throttle are the OBD bytes, side by side as on
the 1E10 (FFFF4B28 / 4B2A). They are in the curated files without [check] (curated now 89 / 83 / 85,
all-channels 1096 / 1086 / 1103). Logged in one F300 on each build at 1500 rpm: 82-84 of 90 values
equal to RAM, the rest values that moved by one update before the RAM read.
Not found: Lambda_B1S1 / O2Current_B1S1 (PID 34), O2Volt_B1S2 (15), O2Trim_Rear (56), ThrottleRel
(45), FuelPres (0A), RunTime (1F), Swg_DutyOut (DID D9ED), Yon_AirByVlv_On (D9EE): no word, as a
float, as the 1E10's integer or as the answer byte, gave the 1E10's answers (1,500 candidates or
more per form). Scm_Acc_Pts2 (4A): the emulated 1E10 stops answering once that value is held, so
there is no reference. Ssf_Trq_TrqReqTot: the 2 MB builds refuse DID DAAC (7F 22 31).

Also: the curated lookup channels of the 2 MB builds may now hold up to 60 (`CURATED_MAX_2MB`), and
the ignition pattern no longer takes HEGOSIGNL (an O2 target voltage) for ignition: the
out_TCM_HEGOSIGNL_TRGTVOLT_D / out_MCM_HEGOSIGNL_TRGTVOLTCATCMP_D outputs (constant 0 in the sweep)
left the curated files of 1E10, 1B10 and 13A200 (they stay in the all-channels files), and on 1E10 /
1B10 out_MSA_ESABASE_HAMSA_D, out_TSA_ESABASE_HAMVSPDDIS_D (1B10 also _HAMTRQDIS_D) came in.

## Running-engine sensors on the 2 MB builds (16 Dec 2026, night)

The channels `prove2a.py` had not found (above) are now proven on 13A200, 3E10 and 13T300, all but
the pump current. What was missing:

- Inputs. With every analog input at 0 the sensor code answers defaults and fault values, and no
  held value can be told apart. `prove2a.RUN_BOARD` boots each build with the A/D values of a warm
  running engine (AN0 throttle 600, AN6 wideband 1840, AN10 A/F reference 2048, AN18 coolant 2000,
  AN21 rear O2 500, AN23 boost 1700; 12 bit, 5 V). An A/D sweep on all three builds gave the map:
  AN0 -> PID 45, AN6 -> PID 34 (lambda and current), AN21 -> PID 15 (count x 5 / 4096), AN23 -> DID
  D9EE, AN18 coolant, AN15 -> PID 11.
- The compare. PID 34 carries lambda and current, PID 15 voltage and short-term trim: only the
  answer bytes the channel moves on the 1E10 are compared (`FIELD`). PID 0A answers fuel pressure
  minus baro, so baro is held at 100 kPa on both ECUs (`COMPANION`). Held values were moved away
  from rounding edges: the 2 MB handlers round where the 1E10 truncates (0.45 V gave 5A against 59).
- Candidate order. The words the request's own handler reads are tried first (from a read trace of
  the request and the handler code: `HINT`), before upstream copies; for 13T300 lambda the search
  had taken an upstream copy (FFF885BC) that gives the same answers.

| Channel | 13A200 | 3E10 | 13T300 | Proven by |
|---|---|---|---|---|
| Lambda_B1S1 | FFF9372C | FFF94A44 | FFF93824 | OBD 34 |
| O2Volt_B1S2 | FFF8BC3C | FFF8CF58 | FFF8BC6C | OBD 15 |
| O2Trim_Rear | FFF8FC20 | FFF90F38 | FFF8FD0C | OBD 56 |
| ThrottleRel | FFF8BC24 | FFF8CF40 | FFF8BC54 | OBD 45 |
| FuelPres | FFF8F0C8 | FFF903E0 | FFF8F1B4 | OBD 0A (baro: FFF8EA14 / FFF8FD2C / FFF8EB00) |
| RunTime (unsigned, 0.064 s) | FFF8B99C | FFF8CCB8 | FFF8B9CC | OBD 1F |
| Swg_DutyOut | FFF92568 | FFF93880 | FFF92660 | DID D9ED |
| Yon_AirByVlv_On (byte) | FFF9128F | FFF925A7 | FFF9137B | DID D9EE |

Curated files now 97 / 91 / 93 channels, all-channels 1100 / 1090 / 1107 (under the ~260 a 2 MB ECU
logs at once only for the curated files). The eight logged in one F300 every 50 ms at 1500 rpm on
each build: 74 of 80 values equal to RAM, the rest moved by one update.

Not proven (16 Dec): O2Current_B1S1. Proven 17 Dec, see the next section.
- Wideband / rear O2 on 1B10: not looked at.
- Second pedal sensor (PID 4A) and torque request (DID DAAC): as before (no 1E10 reference; the 2 MB
  builds refuse DAAC). Not tested again.

## O2Current_B1S1 with the A/F sensor active (17 Dec 2026)

**1E10 0xFFFF9AC0 is right.** The 16 Dec doubt came from the held-value method: the PID 34 handler
(0x52240) reads 9AC0, but 0xFA320 rewrites 9AC0 = raw current 0xFFFF3C20 x correction 0xFFFF9AC8
(1.0 at key on) on every A/D cycle, so a value held at 9AC0 alone does not stay. Swept instead
through its input (AN0, 7 points from 0 to 800 counts): PID 34 bytes C-D = trunc(9AC0 x 256) +
0x8000 at every point (e.g. 0.5027 mA -> 8080, -0.4165 mA -> 7F96). Address and form unchanged;
evidence text updated.

**2 MB: proven live** (`names/o2live2a.py`). With the plant now able to warm the sensor (heater
read-back on TIOC21, the RSPI B IC's multiplexer, steady cam angle: DENSO_PLAN.md, same date), the
sensor goes active and the plant drives the pump current. Plant lambda 1.00 / 0.85 / 1.15 / 1.30 /
0.92: PID 34 C-D = trunc(RAM x 256) + 0x8000 at all five points on each build (-0.374..+0.324 mA),
the 1E10's encoding.

| Channel | 13A200 | 3E10 | 13T300 | Proven by |
|---|---|---|---|---|
| O2Current_B1S1 | FFF93718 | FFF94A30 | FFF93810 | OBD 34, sensor active (also DID D967) |

Curated files now 98 / 92 / 94 channels; in the all-channels files the named channel replaces the
DID_D967 entry at the same address.

## Not found yet

- Knock retard per cylinder (VIDA: Skc_KcsR_cyl1..6) and target boost (Sch_TgtBoostPres): the ECU answers
  their identifiers, but not as straight RAM copies the sentinel test could follow, and the scripts do not
  name them.
- Injection time, oil temperature (the map-axis traces pointed at several candidates; none proven).
- The all-channels files carry every other DID that is a proven RAM copy, by its Denso identifier
  where VIDA gives one, else as `DID_xxxx` [check]: the address is proven, the meaning and the
  float / integer type are not.

## Tools

`denso/names/`: `ecu.py` (boot an image, ISO-TP ask with held RAM values), `didsent2.py` (sentinel test),
`vsdecode.py` / `vsreid.py` / `vsreid2.py` / `vsjoin.py` / `vsname2.py` / `uniq.py` (names from the VIDA
export: scripts in `vida\vida_export2\scripts`, tables in `vida\vida_export\carcom`), `ecu2a.py` / `didall2a.py` / `didsent2a.py` / `obd2a.py` (the same for the 2 MB builds), `spec.py` (the
curated lists), `prove2a.py` (held-value proofs on the 2 MB builds), `lookups_live.py` / `lookup_channels.py` / `map_names.py` (map-lookup channels and names), `build.py` (writes the XMLs and evidence CSVs). They write to %TEMP%\names; no VIDA data
is kept in git.
