# Virtual car on 20FWHJ (ME7.0.1, 24 MHz, S60 T5 manual FWD US)

Branch `wip/20fwhj`. Bin used for anything calibration-dependent: the US T5 file
(`car/me70.py` `T5_US`, `me70.t5()`); `catalog.B('20FWHJ')` is the EU 81FWOVD0 B5244LT
dataset with the same code. Code addresses below are from `ME7_Disasm/builds/20FWHJ`.

    python car/survey.py 20FWHJ          # key on, start, idle, 4000 rpm: faults(0)
    python car/me70.py [boost_max]       # WOT 3rd gear 2000 -> 6300 rpm on the US T5 bin
    python car/tunecheck.py T5.bin --stock T5.bin     # stock vs stock: nothing found

## What is modelled

**Throttle: ETM on CAN (`carsim.Etm`).** ME7.0 has no throttle H-bridge: a separate
electronic throttle module talks over CAN1. The bench reads the ECU's angle request and answers
with the actual angle, so WDKBA follows WDKS (first-order lag, 30 ms).
- ECU TX `0x0010001C` b0-12 = 0x300C70 = WDKS_W x 5000 / 65536 + 750 (calc_TRQ 0x31DA0).
- ETM RX `0x00B00020` (buffer 0xFC7C, handled at 0x322D4 / 0x327E2): b16-28 actual angle
  750..5750 -> 0x300C92 -> 0x300CBA = (x - 750) x 65536 / 5000 (0x32374) -> WDKBA 0x3006CE;
  b32-39 pedal PWM -> PWMAPT_W 0x300CA2 (cross-check with UAP_W 0x300A3C = ch8 << 6);
  b44-48 ETM fault number 0x3006BD (non-zero -> 0x80458); b56-58 ETM state 0x3006BF
  (3 = running, FD92.4 at 0x813B8).
- RX `0x00F00022` b32-47 must be 0xAAAA (flash 0x15162), else the WDKPLEI counter (0x743AE).
- Detected by the code pattern `46 F4 EE 02 .. 46 F4 76 16` (found only in the 24 MHz builds:
  20F*, 20L0MH, 20R1HJ, 20N0MH, 10E*, 10J0MG, 10R1HJ, 1XE*, 00E*, 0XEKMH, 30EUHJ).

**Analog inputs (on-chip ADC, F_ADk = 0xF720 - 2k).** ch0 MAF (UHFM_W 0x3001EC, servoed until
MSHFM_W reads the model flow); ch1 coolant NTC (0x3001F8 -> calc_WTMOT 0x44806: raw >> 8 picks
one of four curves, cold set 0x18832/53/74/95, hot set 0x188B6/D7/F8/0x18919, range byte
0x30103A switched at TMPUPON 0xCA21 / TMPUPOFF 0xCA20, pull-up FDA8.2 -> WTMOT 0x3006F6 ->
TMOTLIN 0x3046F2); ch5 battery; ch6 wideband UA (0x3001E4 -> UULSUV_W 0x30142C -> LAMSONI_W,
0x41882); ch8 pedal (UAP_W = ch8 << 6); ch12 APU 5 V supply; ch14 boost sensor (below).

**Second bank** (A_AD0..15 at 0x300228, external RAM, unpacked at 0x45ADA / 0x45BF4; written
after the RAM test, from 1.35 M instructions): w4 cam solenoid feedback (-> VINWS 0x304758),
w7 UDST_W 0x301054, w9 ambient UDSU_W 0x301056, w10 outdoor temp WTUM 0x300702, w11 brake
UBR_W 0x301052, w13 intake temp UTANS_W 0x301064 -> TANS 0x300812. Defaults `BANK2_ME70`.

**Power-stage feedback** (`Car.feed_me70_io`): cam solenoid (output 0x22 = P7.0 / PWM ch0) on
bank word 4: key-on test calc_VINWS 0x7D614, off > 133 (0x1B255), on < 184 (0x1B254); fuel pump
relay (output 0x13 = P8.1) feedback R_P2.13 = FD9E.13 (0x77648), checked at 0x77C9A (SFPKPE).

**Boost sensor** ch14 -> UDSL_W 0x3001F6 (0x2A3AE) -> PVDKDS_W 0x3022EA =
sat((u << 5) x DSVDGRAD[0x15474] >> 14) + DSVDOFS[0x15476] (0x77F00..0x77F46), 0.0390625 hPa.
Raw ~390 at 1013 hPa; with stock cals the product saturates at raw ~968: PVDKDS_W tops out at 2544 hPa.

**Air model.** Throttle flow from the ECU's own KFMSNWDK (0x141B6, 16 angles x 6 rpm; the US
bin's first angle is 983, not 0). Cylinder flow on the ECU's filling line
ps = rl / fupsrl + pirg (fupsrl 0x30488A x 0.3/65536, pirg 0x304890 / 25.6), with the
kg/h-to-load ratio learnt from rl_HFM 0x301FAE (= (0xF816 + 0xF87C) x 0x2155 / 0x301FB0 - dyn.
term, 0x6AB7E). RL_W at idle comes from the throttle-model path (target 0x301FAA), not the MAF.
Bench step `Engine.dt` = 2.5 ms at 24 MHz.

## Variables (RAM)

| name | address | scale | proven at |
|---|---|---|---|
| nmot_w | 0xF850 | 0.25 rpm | PID, NMOT 0xF84E byte |
| rl_w | 0xF82C | 0.0234375 % | 0x4970A |
| ps_w | 0xF82A | /25.6 hPa | 0x497BC / 0x497D2 (sub_049702) |
| pvdkds_w | 0x3022EA | 0.0390625 hPa | 0x77F46 |
| pu_w | 0x304A90 | /25.6 hPa | 0x77E9C |
| udsl_w (ch14) | 0x3001F6 | raw | 0x77F04 |
| uhfm_w (ch0) | 0x3001EC | raw | 0x2A346 |
| mshfm_w | 0xF818 | 0.1 kg/h | PID |
| rl_HFM | 0x301FAE | 0.0234375 % | 0x6AC10 |
| fupsrl_w | 0x30488A | 0.3/65536 %/hPa | 0x497EA |
| pirg_w | 0x304890 | /25.6 hPa | 0x497DE |
| plsol_w | 0x301FF2 | 0.0390625 hPa | 0x6AD6A (PLSOL 0x30089B = >> 8) |
| rlsol_w | 0x300BD8 | 0.0234375 % | 0x2F3DA |
| rlmax_w | 0x3010AC | 0.0234375 % | 0x46E3C |
| ldtvm | 0x300711 | 0.390625 % | PID |
| wped_w / WPED | 0x300A4C / 0x300588 | 100/65536 / 100/256 % | 0x24DCC / PID |
| wdks_w | 0x30200A | 100/65536 % | PID, ETM TX |
| wdkba | 0x3006CE | 100/256 % | ETM RX |
| msdk_w | 0x301F90 | 0.1 kg/h | PID |
| tmot / tans | 0x300813 / 0x300812 | 0.75 - 48 C | 0x60040 / 0x5F520 |
| lamsoni_w | 0x300EF6 | /4096 | 0x41882 |
| lamsbg_w | 0x30122C | /4096 | 0x544A8 |
| fr_w | 0x300FA0 | /32768 | PID |
| zwout | 0xF807 | 0.75 deg | PID |
| ti_b1 | 0x30128E | (scale not checked) | PID; no TE_W found |
| miist_w / mifa_w | 0x300B90 / 0x300B24 | 0.0015259 % | 0x2E818 / 0x2DD56 |
| immobiliser lock | FD66.4 | bit | set/cleared from MOB_STATE 0x30A009 (0x61B78) |

Calibration: KFMSNWDK 0x141B6, DSVDGRAD/DSVDOFS 0x15474/0x15476, DSUGRAD/DSUOFS 0x1F766/0x1F768,
TMPUPON/OFF 0xCA21/0xCA20, VINWS thresholds 0x1B252..0x1B257, ETM monitor word 0x15162,
Level-2 ROM test table 0x17A1A / 0x17A2A (0x35C78). From the parallel port study, not
re-checked here: MLHFM 0x13748, MLOFS 0x13B4A, use_MLHFM 0x48E70.

`car/me70.py` `V` has these for status lines; `addrs.SW_OVERRIDES['20FWHJ']` has the
addresses the car uses (and drops the ported ones that were wrong).

## Results (US T5 bin)

Faults, survey: before (16c3819) SFPBREMS SFPDSVLU SFPKPE SFPNWE stored, SFPTA pending, rl 0.0
at 4000 rpm; now none stored, none pending. Idle 684 rpm (NSOL 670), ps 433 hPa, rl 26.5 %.

WOT 3rd gear (`me70.pull()`): no resets, no faults. Boost reaches the request at ~1.9 s
(2376 rpm); then pvdk / plsol_w: 2018/1856 hPa at 2750 rpm, 1937/1921 at 3360, 1957/1992 at
4040, 2006/2066 at 5060, 1829/1846 at 6290. rl / rlsol 150/142 at 2900, 142/143 at 3360,
151/159 at 5000, 130/132 at 6200. ps_w tracks the bench (1924 vs 1941 hPa at 3285 rpm).

## Lambda closed loop (17 Dec 2026)

Fuel: since bbe6a9b the lock bit FD66.4 is held clear (approved), the injectors fuel. Closed loop
(FR_W 0x300FA0 = FRM_W 0x300F9C x ..., 0x43E06) runs when FD44.0 is set: FD44.0 = FD40.15 and
codeword 0xC97E.0 (0x4318A). FD40.15 (0x42468) needs 0x300F4E bits 0 and 1, FD3E.6, FD42.0,
not FD40.10, not FD5A.6. The chain that was missing on the bench:

- **Start end** B_STEND FD8A.12 (0x7921E): set once NMOT > curve 0x1B21F(TMOT) = 20 (800 rpm),
  while FD8A.11 (start) is set. The bench went straight from the 900 rpm crank to the idle model,
  which stepped down from the ECU's still-lagging rpm: nmot never passed 684, FD8A.11 stayed set.
  FD8A.12 feeds 0x300F4E.0 (0x42408), FD42.3 (0x41FFC), the sensor-ready logic (0x415C0, 0x419BE),
  and FD8A.11 clears the dew-point integrator 3047EC every call (0x3F40E).
  Fix: `Car.start` holds the crank rpm for `Car.FLARE_S` = 0.5 s with the idle model off (start flare).
- **Dew point** FD3A.2 (0x3FA12, exhaust-temperature model calc_TKATM): integrator 3047EC
  (sum of ML x pipe temperature, 0x3F42E..0x3F560) must pass a threshold from map 0x1BD74
  (axes 3047A4 = f(start pipe temperature 30467C), 3047AC = f(TMST)) x factors 0x18572 / 0x18570:
  ~2570 here. The pipe temperature memory lives in external RAM 0x30A000.. (30A001/2 cooling
  factors from engine-off time, 0x3EB5E); the bench boots with that RAM invalid (FD5A.10, as after
  a battery disconnect), so every bench start is a cold-pipe start. No bench change; it is the ECU's
  real wait: ~410 s at warm idle, ~90 s at 2500 rpm cruise.
- **Heater enable** FD3C.12 (0x41028) = UB <= 220 and (dew point and FD3C.14). Heater PWM bit
  FD3C.13 (0x41244), rear heater FD3E.0 (0x41534).
- **Heater feedback**: the low-side lines come back on second-bank word 0 (UHSV 0x3006FE, 0x45BA2)
  and word 2 (UHSH 0x3006FC). Checks 0x63F52.. (front: on < 184 [0xD053], off > 120 [0xD052]) and
  0x639B8.. (rear, 0x19C02 / 0x19C03). The bench held both at battery, so SFPHSV 3403 and SFPHSH
  3103 were stored as soon as the heaters came on. The generic heater search had picked FFE8.0
  for word 2; `addrs.SW_OVERRIDES['20FWHJ']['HEATERS']` now names both (Car.feed_heaters).
- **Sensor ready** FD3E.7 (0x419E0): FD3C.12, start ended, post-start window 3006EA.2 over (80
  calls), |LAMSONI - 1| > 20/4096 for 10 calls (0x41908, bench ripple); FD3E.6 follows after a
  UB-dependent delay (0x4158E).

Result (`cl.py`-style run: start, idle, 2500 rpm cruise at 15 % pedal, stop, idle), US T5 bin:
before: FD8A 0x0A22 (start never ended), FD3C.12 0, FD44.0 0, FR_W 1.0000 for the whole run.
After: dew point / heater / sensor ready / B_LR at 126 s (after ~90 s of cruise); FR_W moves
0.89..1.03 at cruise (FRM 0.91..1.01 while the ECU starts purging, RKTE 0 -> 45), at idle
afterwards fr 0.985..1.025. With 7 % lean injectors (`Engine.inj` 0.93): FRM ~1.07..1.08 at cruise, then RKAT
learns at idle (0 -> 36 in 2 min) and FRM returns to 1.00. FRA_W needs longer part load (1.0000
after 5 min). Warm idle only: B_LR at 416 s. Faults: none stored, none pending, no resets (also
with `Engine.map_sensor` = the stock SD sensor on the SD build: B_LR at the same point).
WOT after closed loop (3rd, 1740 -> 6300 rpm): lamsbg 1.00 to 5000 rpm, then 0.89 at 5300,
0.81 at 5670, 0.76 at 6300; bench lambda follows (0.754 at 6300); no faults, no resets.
`python car/me70.py`: unchanged boost/load, stored [] active {}.

## Still missing

- External RAM 0x30A000.. (exhaust-temperature memory, RKAT_W 0x30A13C) is not kept between
  bench runs: every start is a cold-pipe start, so closed loop waits for the dew point.
- TE_W not found (TI_B1 only), so injector duty in tunecheck is nan.
- Spark: the knock model is the 50GPHJ fit; not checked on 20FWHJ.
- At idle the ECU's msdk (16.3 kg/h) is below the bench flow (22.5): the bench blade uses the
  map's top-rpm column plus `LEAK_KGH`; the ECU's throttle-model adaptation is not reached.
- `car/pull.py` itself is still 50GPHJ-only; use `me70.pull()`. For XP (> 2560 hPa) pass
  `boost_max` (e.g. 2.0); PS_W's ceiling is 0x30111E and PVDKDS_W saturates at 2544 hPa with stock
  DSVDGRAD, so a 4-bar sensor pair needs both cals changed.
