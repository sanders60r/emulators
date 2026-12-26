# 50GPHJ on-chip ADC channel map (found by emulator sweep, 25 Nov 2026)

Method: boot factory 50GPHJ in the emulator, run 3 s, set one ADC channel to
0x080 and (separately) 0x380, run 0.9 s more, compare every named variable in
50GPHJ_VIDA_PID_RAM.csv against an unchanged control run.
Raw copies of every channel land at F_AD0..F_AD15 = 0xF2DC down to 0xF2BE.

| ch | reacting variables | meaning |
|---|---|---|
| 0 | UHFM_W 0xF2DE | MAF (HFM) voltage |
| 1 | UDKP1_W 0x301952, WDKBA 0x301792, WDKBA_W 0xF45E | throttle pot 1 -> throttle angle |
| 2 | UDKP1V_W 0x301950 | throttle pot 1 (second read / reference) |
| 3 | UDKP2_W 0x301954, IPSN_UM | throttle pot 2 (monitoring) |
| 4 | (raw only) | unknown |
| 5 | UB 0x301839, WUB, WUB_W 0x30194A, UBSQ, UBRSQ_W, B_NKFL | battery voltage |
| 6 | UULSUV_W 0x30194C | lambda sensor voltage |
| 7 | (raw only) | unknown |
| 8 | SP1S_UM 0x301889 | sensor supply / pedal 1 (monitoring) |
| 9 | UTFUEL1_W 0x301942 | fuel temperature voltage |
| 10 | (raw only) | unknown |
| 11 | UCP 0x3014D2 | (UCP) |
| 12 | UPVG 0x30126E | pressure sensor voltage |
| 13 | TMOT 0x30163A, TMOTLIN, TMOTVT, TMOT_UM | coolant temperature |
| 14 | (raw only) | unknown |
| 15 | (raw only) | unknown |

Intake air temperature, manifold pressure and pedal do not react to the on-chip
ADC; they most likely come in over the SSC from the port-extender chip
(the unclassified 16-bit SSC device on P2.7), which the emulator still answers with loopback.
