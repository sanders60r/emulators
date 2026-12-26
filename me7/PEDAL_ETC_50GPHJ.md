# 50GPHJ pedal, throttle and Level-2 monitoring in the emulator (26 Nov 2026)

Goal: get a real pedal into the emulator. Then torque request, throttle, load and boost
follow from the firmware itself. That would allow tune checks and log replay.

## Pedal sensor: two tracks, both found
- **Track 1, analog: ADC channel 8.**
  - The CC19 interrupt samples F_AD8 (0xF2CC) into 0xE2B6, which goes to 0x301938.
- **Track 2, PWM: P8.3 / CC19 capture.**
  - The CC19 ISR (0xD47C0) PEC-copies T1 into 0xE2AE/B0/B2 on each edge.
  - It computes the period (0x302DE6), the high time (0x302DE8) and the ratio
    0x302DEA = duty × 512.
  - The ratio goes to 0x30193A, and then to 0x3018F6 (<<1).
  - Accepted at 100 and 200 Hz; rejected at 500 Hz and above.
- **Plausibility (0x39FD2):** ch8 / 4 is compared with ratio / 2, so the two tracks
  agree when **ch8 raw = duty × 1023**.
- **Emulator:** `FastEmu.pwm(k, hz, duty, cc=(19,), port='P8', bits=(3,))` is new
  (`cpu_pwm` in the core). With ch8 = round(duty × 1023) and a 200 Hz PWM:
  - both tracks read correctly: 0x301938 = ch8, 0x30193A = duty × 512;
  - the ECU's own track-mismatch bit FD06.11 stays clear.

## Why wped_w (0x301902) still reads 0
- 0x3A3D8 sets FD08.1 (pedal substitute value: 0x3018FC = cal 0x1263C × 4 = 116) whenever:
  - FD80.15 is set (**B_PWGNOTUM**: the function-monitoring fault reaction "pedal sensor → idle");
  - or FD68.13 is clear;
  - or 0x300108.0 is set;
  - or one of the 0x301255 fault bits is set.
- **FD80.15 is set by the Level-2 monitoring** (0x36484…0x36540):
  - It compares F_AD8 / 4 with **0x301920 / 4**.
  - 0x301920 is copied (0x3FEAA) from **0xF544**, word 11 of a 15-word buffer at
    0xF52E–0xF54A.
  - In the emulator that buffer is only ever cleared (0x8A1C4).
  - It is not filled by ADC PEC (always to 0xF2BE), the CJ125 PEC (0xE4E4/E6) or the UM
    frames (RX buffer 0xE422 + 2i).
  - **Finding who fills 0xF52E is the open item.** Leads:
    - the 3-word SSC frames (XX40, XX00, XX00) that the emulator now answers with loopback;
    - the generic SSC block routines at 0x32748–0x32812.
- 0x36540 also sets FD80.1 (B_I_SKA_UM, irreversible safety fuel cut).

## Throttle (ETC)
- Pots: ch1 = pot 1, ch3 = pot 2. On a real car they are complementary: raw1 + raw2 = 1023
  (UDKP1_W 664 + UDKP2_W 3428 = 4 × 1023).
- Lower stop is about raw 113 (UDKP1ASR_W 453 / 4).
- A Python servo (move ch1 by 0.3 × (WDKS 0x30172A − WDKBA 0x301792) every 20k
  instructions, clamp 113–900, start after 1–2 M instructions, ch3 = 1023 − ch1):
  - clears the pot range / plausibility faults (FD6E 0x6C03 → 0x6000; B_DKP1E clears);
  - tracks the setpoint, which holds at the limp position (33) because of B_PWGNOTUM.
- Still to do: make the servo part of the bench, check UMA learning (FD6C.12 B_UMAAUB).

## Other SSC devices identified
- **P2.7 = CJ125 wideband lambda IC.** Commands 0x4800 IDENT, 0x7800 DIAG, 0x56xx
  INIT1 write, 0x5A/0x6C/0x7E. PEC0/PEC4, parser at 0x6EAC8. It answers loopback today;
  a CJ125 model (DIAG = 0x28FF "all OK", IDENT = 0x6x) would remove the lambda faults.

## Update, 26 Nov afternoon: the virtual car runs (`car/carsim.py`, `car/wot.py`)

### Second analog bank, solved
- The table at 0x119E4 lists the analog result address for channels 0-31:
  - channels 0-15 = 0xF2DC…0xF2BE (on-chip ADC);
  - channels 16-30 = **0xF52E…0xF54A**.
- The diagnostic reader (0x64164) checks that bits 12-15 of each word = channel & 15, so these are ADDAT-format results from a second converter.
- Nothing in the emulator fills them yet. The bench feeds them (`force_word`) with real-car raw values from the VIDA PID table.
- Words found so far:

| Word | Channel | Signal | Real-car / bench value |
|---|---|---|---|
| w1 | 17 | intake air temperature UTANS | 407 |
| w2 | 18 | brake pedal voltage UBR | 1023 |
| w4 | 20 | 5 V half supply | 511 |
| w8 | 24 | AC pressure | — |
| w9 | 25 | ambient pressure UDSU | 809 |
| w10 | 26 | **boost pressure sensor UDSVD** | see below |
| w11 | 27 | monitoring copy of pedal track 1 | must equal ch8 |
| w14 | 30 | E-box fan | 873 |

- Boost sensor (w10) scaling: p_mbar = 0.078125 × (((raw×64)×gain >> 16) + offset), with gain at 0x171A2 and offset at 0x171A4. Raw ≈ 326 at 1013 mbar.
- With w11 = ch8, the Level-2 pedal check passes:
  - B_PWGNOTUM (FD80.15) clears;
  - **wped follows the pedal.** Duty 0.08 = released (real-car value), 0.6 = 100 %.

### Throttle learning and limp
- UMA (lower-stop) learning only runs on a blank EEPROM ("first initialisation"). It fails there and sets B_UMAUAB FD6C.12 → SKA.
- Real cars have 0x303353 = 0x07 (EEPROM-backed learn flags; 9 of 11 real RAM dumps). The bench writes it at 2 M instructions, which skips first-init learning.
- Position controller (0xC6780):
  - error = F446 (DLR setpoint) − F45E (WDKBA_W);
  - output magnitude in 0xF440 (unsigned), going to PWM2 (FE34) duty;
  - direction in FD68.3 (1 = open), also on P7.2 / P7.7;
  - **H-bridge enable is P2.11.**
- Pot model with default EEPROM learn values:
  - lower stop raw 158, NLP raw 256;
  - WDKBA_W ≈ 5.36 per raw count;
  - pot 2 = 1023 − pot 1;
  - amplified pot-1 channel (ch2, used near the stop) = 657 + 4.16 × (pot1 − 158), from the learned gain 1065/256.
- Spring checks at key-on (about 0.7 s): with P2.11 low the blade must return to NLP, or B_FPRZAB / B_FPROAB → limp (FD70.5 B_DKNOLU) and SKA.
- `Throttle` (servo mode): the blade follows F446; with P2.11 low it springs to NLP. **No limp, no SKA.**
- A motor + spring plant (`MODE='plant'`) is there but not tuned.

### What runs now
- Key-on, crank, idle at 880 rpm, pedal steps at 2500 rpm: 0 resets, no throttle faults.
- The torque path responds: 30 % pedal → rlsol 133 %, plsol 1.93 bar; full pedal → rlsol 137-139 %.

### Next
- **Engine air model.** The "perfect engine" (MAF = the ECU's own throttle-model flow msdk) loops at idle (throttle runs open) and gives impossible te. Needed: cylinder flow = f(rpm, manifold pressure), throttle orifice flow, turbo pressure from wastegate duty.
- **CAN:** vehicle speed and gear (gangi = 0 → neutral limits). ldtvm stays 0, so LDR is not active yet.
- CJ125 model (lambda), and finding the real filler of 0xF52E (probably a second ADC over SSC).

## Update 2, 26 Nov: engine, boost, coolant, a WOT pull (`car/engine.py`, `car/pull.py`)

### What was added
- **Engine model (`Engine`).** A mean-value engine. Manifold pressure balances throttle orifice flow (67 mm bore) against cylinder flow (2.52 l, VE 0.88). The MAF ADC is servoed until the ECU's own mshfm_w equals the model airflow.
- **Turbo.** Boost (pvdk) follows rpm, airflow and the ECU's wastegate duty ldtvm, with a 0.35 s lag. It reaches the ECU through bank-2 word 10.
- **Vehicle (`Vehicle`).** 1750 kg, 3rd gear (39 rpm per km/h), torque ≈ 2.3 Nm per % load. rpm follows the wheels. Vehicle speed is forced into VFZG / VFZG_W (`Car.speed`) until CAN is modelled. The ECU then computes gangi itself.
- **Coolant (`Coolant`).** The sensor is a dual-range NTC:
  - curve 0x23CD4 below a threshold;
  - above it the ECU sets 0x301636.0 (FD8E.2, pull-up switch) and reads curve 0x23C82.
  - A fixed ch13 value reads right at first, then tmotlin jumps to 139.5 °C and TMOT decays to a substitute (~50 °C). The model answers on the active curve, and TMOT holds 90 °C.
  - Forcing TMOT directly instead trips torque limits (mifa 1.9 %). Don't.
- **Override (documented).** SFPLDE (0x303B50 bit 0, wastegate valve power stage) is cleared after init. Without that, LDR is off (0x301850.0 = 0) and ldtvm = 0. Forcing it before init trips reset 0x12 (RAM init check).

### Boost control
- LDR is enabled at 0xD8B98 when all of these hold:
  - no FD70.9 / FD70.5;
  - SFPLDE.0 clear;
  - B_LL (FD1C.13) set;
  - 0x305748 > 0x4000;
  - B_STEND.
- Wastegate duty: 0xDAD58, final value at 0xDAED4.

### First WOT pull, stock 50GPHJ, 3rd gear, from 2000 rpm (`car/pull_50GPHJ_stock_2026-11-26.txt`)

| rpm | rlsol (%) | rl (%) | plsol (mbar) | pvdk (mbar) | ldtvm (%) | zwout (°) |
|---|---|---|---|---|---|---|
| 2000 → 2700 | 158 | climbs to 165 | ~2360 | climbs to 2200 | 95 → 80 | 38 → 7 |
| 2700 → 4500 | 156-160 | ~168-172 | 2240 → 2060 | ~2170 | 75 → 69 | 6-13 |

- From ~3400 rpm the EGT model (tabgm) passes ~530 °C and lambts asks for 0.84-0.90. **lamsbg stays at 1.047**: the enrichment never reaches the lambda setpoint.
- At ~4500 rpm (tabgm ~760 °C) rlsol drops to 45 % and the MIL state is set.
- **Root cause: unmodelled diagnostics.** About 80 fault paths are active (`car/faults.py`), including:
  - injector power stages SFPEV1-5;
  - wideband lambda SFPICLSU / heater;
  - purge valve, brake switch, wheel speed, fuel temperature;
  - SFPLDE keeps re-asserting.
- With the lambda sensor and power stages reading as faulty, the ECU cannot enrich, so it protects the exhaust by cutting load.

### Next, in order
1. **SSC power-stage chips.** Frames 0xXX40, 0xXX00, 0xXX00 on P7.7, P8.1 and P6.6, PEC0/PEC4 job list at 0x32A80. Answer "no fault" so SFPEVx, SFPLDE, SFPTEVE etc. clear by themselves; drop the SFPLDE override.
2. **CJ125 + LSU model.** IDENT/DIAG OK, and a pump current that follows the injected fuel vs air, so lambda control, enrichment and component protection work.
3. **CAN** for wheel speed / brake / gear, replacing the forced VFZG.
