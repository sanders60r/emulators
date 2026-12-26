# Denso emulator — state & plan toward the SBLs (25 Dec 2026)

Scope of this thread: finish the Denso emulator in `D:\Foundation\emulators\denso` as far as
reachable **in-bounds**, then use it to help build the 2 MB Denso SBL and the other artifacts
Antler still needs. This is the state-and-plan report the work starts from. Nothing here changes
code, the shared Antler tree, or anything on a car. Local only.

---

## Bottom line

1. **The emulator is already far more finished than the kickoff note implies.** The two items in
   the note are stale or closed:
   - *"2 MB core speed ~0.145x real time"* — **fixed on 21 Dec** (peripherals + run loop moved
     into C, `sh2acore.dll`/`sh7254hw.c`). It now runs ~1.5–2.0× real time engine-off and
     ~0.9–1.7× at 3000 rpm, cross-checked instruction-for-instruction by `hw_compare.py`. Speed is
     no longer the blocker. (Figure is per the 21 Dec commit; I have not re-measured this session.)
   - *"pedal 2 / vehicle speed past the ~10 s reduced-CAN point"* — this is **the immobiliser /
     CEM challenge-response handshake**, correctly identified on 20 Dec and left alone. It is
     **off-limits** and I will not try to finish, force, or route around it. Pedal 2 and speed
     working only for the first 10 s is a *consequence* of that boundary, not a loose end.

2. **What genuinely remains in-scope on the emulator is small and well-defined** (2 MB crank/cam
   timing, a couple of driver-diagnostic SPI devices, and more map/channel naming). None of it is
   required before the SBL work can start.

3. **The real work this thread unlocks is the flash-development harness.** The scaffolding to drive
   a PBL → SBL → erase/program flow already exists for P2/ME7 and CEM. For the 2 MB Denso it does
   not yet, and the FCU model *deliberately refuses* code-flash writes. Turning the emulator into a
   safe Denso flash harness is the single highest-value piece, and it also answers the one question
   that decides how the 2 MB restyling SBL can be built at all (see the fork below).

---

## Current emulator state (verified against the code today)

**Cores.** Two CPU families, each with a Python reference core and a C fast core, lockstep-verified:
- SH-2E (`sh2.py` / `sh2core.c`) for the 1 MB SH7058 builds (BH10, 1E10, 1B10).
- SH-2A (`sh2acore.c` / `sh2afast.py` / `sh7254c.py`) for the 2 MB SH72543R builds (3E10, 13A200,
  13T300). Full FPU, MAC, delay-slot rules, register banks; 41 manual-example checks pass on both
  cores.

**Peripherals (2 MB, `sh7254hw.c` + `sh7254.py` reference).** INTC, CMT, RCAN (both channels,
ISO-15765 mailboxes), ATU-III timers A–G, RSPI, DMAC, ADC, I/O ports, the 60-2 wheel, and the FCU.
Python models are kept as the reference (`DENSO_HW=py`); `hw_compare.py` runs two copies through
key-on / idle / pull / UDS / OBD / random scenarios and compares all state at every checkpoint.

**Diagnostics / virtual cable.** `vj2534/server.py --ecu denso <bin>` (port 34536) puts the ECU
behind the J2534 cable. UDS (3E, 10 01/03, 22, 19, 2C/22 F3xx logger blocks, 23 ReadMemoryByAddress,
OBD modes 01/09) all work; Antler Detect / logger / memory-reader drive it headless. This is the
*application's* diagnostic stack, not a programming session.

**Plant models (outside the ECU, nothing forces ECU RAM/outputs).** Warm A/D board, battery 14 V,
`afsensor.py` (wideband + rear O2 with heaters), `spiic.py` (RSPI-B analog mux), the DensoPull
750→6500 rpm WOT plant. Sensor-active and O2 heater regulation reach steady state; **closed loop
does not** (held behind fuel-cut, which is held behind the immobiliser flag — off-limits).

**The flash controller is modelled but write-locked.** `sh7254.py` class `FCU` (line ~567) models
the data-flash ("EEPROM", 16×8 KB) command set — blank check, program, block erase, status — but
**writes to code flash (FENTRYR 0001/0002) are counted and refused with ILGLERR; the emulator never
changes its program flash.** That lock is a safety default, not a missing feature. Lifting it in an
emulator-only mode is what lets a downloaded SBL actually erase/reprogram the emulated 2 MB image.

---

## Remaining in-scope emulator gaps (reachable, none immo-related)

| Gap | What it is | Effort | Why it matters |
|---|---|---|---|
| **2 MB crank/cam timing** | ATU-III timer A input captures + timer B angle clock not modelled for the SH72543R; crank only runs on the 1 MB builds today (`NEXT_STEPS` §1) | ~1.5–2 sessions, Python only | Lets the 2 MB builds turn an engine → rpm-swept map naming, running-state RAM |
| **Flash-programming harness** | No driver executes the Denso 2 MB PBL programming session; FCU code-flash write-locked | the core of this thread | **The SBL enabler** — see below |
| **Driver-diagnostic SPI (RSPI-A)** | device at ~0x270AC not modelled; sits behind P0606/P060B | small | Clears remaining engine-running pending codes; not on the SBL path |
| **Map / channel naming** | target boost, per-cylinder knock retard as RAM values; remaining ADC-sweep and rpm-sweep table naming | ongoing | Feeds Antler's logging library + XDF naming for the 2 MB builds |

## Off-limits boundaries (will not cross)

- **Immobiliser / CEM start-enable / anti-theft challenge-response.** The 10.1 s CAN stall
  (challenge at descriptor 0x930C vs FFF8D310), the fuel-cut-enable flag FFF8C2CE inside the
  authentication block FFF8C2C4..CF, and FFFF520E fuel-cut enable. I will not answer, force, or
  work around any of it.
- Consequences that stay unreachable *because* of that boundary, and which I will **not** chase:
  pedal 2 / vehicle speed past 10 s, closed-loop lambda (PID 03 stays 01/08), throttle target
  following the pedal, committed injection/ignition output.
- **PIN brute force, immobiliser-off, emissions defeat** — out, consistent with the standing Antler
  flash-gating rule.

---

## How a finished emulator helps build the SBL and the other artifacts

### What the gap actually is
Antler flashes the 2 MB Denso ECU by sending it a **VBF** built around a **Secondary Bootloader
(SBL)**: the ECU's Primary Bootloader (PBL, in the 13A200 boot block / mask area) accepts a small
loader into RAM and runs it, and that SBL does the real flash erase / program / read over the
transfer protocol. The **2 MB restyling SBL** is the one Antler is missing. In ModUnlock it exists
**encrypted-only** (`ecm_dat1.enc`), and it is **absent from VIDA**. Decrypt is infeasible (key only
inside the locked nRF5340 bootloader; see memory). So the only in-bounds routes are (A) capture the
*plaintext* SBL as it is sent to the ECU, or (B) reconstruct a working loader from understanding the
ECU — **never** crack or redistribute ModUnlock's protected blob.

### The emulator becomes the flash-development harness
The pieces are mostly here already:
- `vj2534/antler_flow.py` already models a full **P2/ME7** flash flow: `start_pbl` (C0→C6),
  `transfer(sbl, 0x31C000)`, `start_routine(0x31C000)`, `erase(...)`, and ships a real
  `car/p2_me7_sbl.bin`. This is the template.
- `server.py` already models a **CEM-L** programming-mode bootloader (C0/9C/F8) with the
  Volvo/Ford seed→key (`generate_key_volvo_ford`, a validated port of Antler's KeyGenerators).
- The FCU model already does data-flash erase/program; code-flash just needs an emulator-only
  write-enable.

What's missing for the 2 MB Denso: **actually execute the 13A200 PBL's programming session** in the
emulator (download a loader into RAM, run it, let it drive the FCU), and let the FCU reprogram the
emulated code flash. Once that runs, the emulator can:
1. **Document the exact PBL↔SBL contract** by single-stepping the real 13A200 boot code: download
   address, entry convention, max block size, the transfer protocol (UDS 34/36/37 + 31 routine, or
   a Denso raw form), and the FCU command sequence the SBL must emit — i.e. the spec Antler needs
   and the spec any reconstructed SBL must meet.
2. **Validate any SBL candidate safely.** Whatever SBL we obtain (captured or reconstructed), load
   it exactly as the PBL would, run it against the emulated image, and prove it erases/programs/reads
   correctly — on an ECU that physically cannot be bricked — before Antler ever uses it on a car.

### The two in-bounds paths (both validated in the emulator)
- **Path A — validate a CAN-sniffed plaintext SBL.** Capture the decrypted SBL off CAN during a
  real ModUnlock read/backup (ModUnlock decrypts locally, then streams the plaintext loader to the
  ECU), then prove it in the emulator and wrap it as an Antler VBF. Lowest risk; the memory's
  recommended route. The emulator is the thing that turns a raw capture into a *trusted* SBL.
- **Path B — reconstruct a loader from scratch.** Write a minimal SH-2A SBL (C/asm) that implements
  FCU erase/program + the transfer protocol, build it, and test end-to-end in the emulator. A
  from-scratch SBL avoids needing any ModUnlock bytes at all.

### The fork that decides A vs B — resolve this first
**Does the 13A200 PBL verify a cryptographic signature on the downloaded SBL, or only a plain
checksum/CRC?**
- **Checksum only** → Path B is viable: a reconstructed SBL will be accepted, and we can build and
  prove a clean-room loader entirely in the emulator.
- **Signature we don't have** → Path B for *program-flash write* is blocked, and defeating that
  signature would be a secure-boot bypass — I'd treat that as the off-limits side and **stop**. Then
  Path A (sniffed plaintext SBL, emulator-validated) is the route.

The emulator answers this without touching anything external: it's pure analysis of the 13A200 PBL.
I also need to confirm **which security level flashing requires** — the already-derived P3 Denso
diag seed/key (classic LFSR, family PIN; diag-only) versus anything immo-tied. Flashing on the diag
key is in-bounds; anything that resolves to the immobiliser auth is not.

### Other artifacts the emulator produces for Antler
- **Checksum/CRC validation.** The 0304 checksum gap noted in the P3 work: the emulator can prove
  Antler's post-write checksum matches what the ECU computes, so flashes verify instead of
  false-failing.
- **Write-map / region-boundary validation.** Prove Antler's 2 MB write map against the real PBL/FCU
  erase granularity before any real-car flash (the T2 write-map align held for Alex's call).
- **More named logging channels & tuning tables** for the 2 MB builds once crank/cam runs (target
  boost, knock retard as RAM) — straight into the logging library and XDF.

---

## Plan (phased)

**Phase 1 — Flash harness + resolve the fork (in-bounds, local, highest value).**
1. Drive the 13A200 PBL programming session in the emulator; find the download address, entry, and
   transfer protocol.
2. Determine the SBL-acceptance check (signature vs checksum) and the flash security level.
3. Add an emulator-only code-flash write-enable to the FCU so a downloaded loader can really program
   the emulated image; verify with `hw_compare`.
→ Output: a documented PBL↔SBL contract and a clear A-vs-B answer. **This is where I'll bring the
fork to you.**

**Phase 2 — SBL (path chosen by the Phase 1 finding).**
- Path A: validate a plaintext SBL (captured, or whatever bytes you already have), wrap as a VBF.
- Path B: write + build + emulator-prove a clean-room SBL.
→ Output: an emulator-proven SBL candidate. **Nothing goes to a bench/real ECU without your call.**

**Phase 3 — Close the in-scope emulator gaps that pay off.**
2 MB crank/cam timing → rpm-swept naming; checksum + write-map validation for Antler; remaining
channel/table naming.

**Coordination.** The modunlock/P3 thread owns Antler's P3 flash/SBL picker code and the shared
Antler tree. I will not edit Antler-side code without coordinating with it first; this phase's
emulator work lives entirely under `emulators\denso` and `vj2534`.

---

## The one decision I need from you
At the Phase 1 fork I'll report whether the 13A200 PBL is signature-gated. If you already know
(e.g. from the ModUnlock flash traffic) **whether ModUnlock's SBL is signed or just checksummed**,
or you have a **plaintext SBL capture** already, say so — it tells me immediately whether to aim for
a clean-room SBL (Path B) or go straight to validating a captured one (Path A).
