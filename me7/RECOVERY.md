# Cold power-on recovery over OBD (ME7, P2) — emulator results, 28 Nov 2026

    python car\recovertest.py STOCK.bin [ABCDE]
    python car\recover2.py STOCK.bin

Question: can a Volvo ME7 whose engine software is broken be written again over the OBD plug,
with nothing from that software (no Detect car, no answer, no note from an earlier write)?

## What the boot code does at every key-on (50GPHJ, boot section 0x0000-0x7FFF, never written by Antler)
- It waits about 20 ms (loop around 0x0D30-0x0D60) for a CAN frame to its loader.
- Then it reads the word at 0x8000 (0x0350): if it is a jump (low byte FA or EA) it starts the
  software at 0x8200 (0x0360); otherwise it goes back to waiting (0x032C) and stays in the loader.
- So an erased or half-erased software (0x8000 = FFFF) never starts: the ECU sits in its loader.
- A software that starts but hangs or doesn't talk can still be caught in that 20 ms window,
  but only if the tester is already sending when the ignition comes on.

## Results (50GPHJ US factory file; real PBL from the image, real Antler P2 SBL)
| Case | ECU starts with | Sleep broadcast FF 86 every 5 ms | Result |
|---|---|---|---|
| A | healthy software | from key-on | caught in the loader, written, RUNS |
| B | software erased (FF from 0x8000) | from key-on | stays in the loader, written, RUNS |
| C | erase done, write stopped at 0x40000 | from key-on | as B, RUNS |
| D | software that loops forever at its first instruction (0x8200) | from key-on | caught, written, RUNS |
| E | same as D | starting 300 ms after key-on | **missed**: the software already runs, C0 not answered |

recover2.py: after the catch, `C0 -> C6` confirms it; then Antler's normal start (2 s of FF 86,
then C0) answers C6 again, and the SBL loads and starts. So a recovery mode only has to add the
catch in front of the unchanged flash path.

## Not covered
- Only 50GPHJ (1 MB). The other ME7 builds share the PBL design; not run.
- P80 / P2_250 (250 kbit) and ME9 (P1, different chip and loader): not tested.
- A software that hands CAN off and resets in a loop: expected to be caught on one of the
  resets (each passes through the 20 ms window), not tested.
- Real-car timing of the ignition and the cable: on the car the ECU is powered from the main
  relay after KL15, so the window starts a little after the key turns.
