"""Apply Flash Suite's 28 core edits (message 8, section 9) to c167core.c.

Usage (from D:\\Foundation\\emulators\\me7):
    python merge_flashsuite_core.py c167core.c --dry-run
    python merge_flashsuite_core.py c167core.c
(The 28 edits are built in; the message file is not needed.)

- Checks the base file's MD5 against the one Flash Suite named (32f26c03...).
  If it differs, it stops: our core has moved on, and the edits were made for that exact copy.
- Applies the edits in order. Each anchor is searched from where the previous edit landed;
  if it isn't found there, the whole file is searched and it must occur exactly once.
- Writes c167core.c.before_flashsuite (backup) and the edited c167core.c.
- Nothing is written with --dry-run or if any edit fails.
"""
import hashlib, re, sys, shutil

BASE_MD5 = "32f26c03b09a46c8ccc5cd896360c573"

# Section 9 of Flash Suite message 8, embedded so no other file is needed
EDITS_MD = r"""
## 9. Core edits to your c167core.c (apply in order)

**Change 1.** After:
```c
    uint32_t *prof;
```
insert:
```c
    /* strict C167 behaviour (Flash Suite additions, off by default = original behaviour):
       bit 0 stack overflow/underflow traps (STKOF/STKUF, UM 5.9), bit 1 class B traps (UNDOPC, PRTFLT, ILLINA)
       instead of stopping, bit 2 IDLE waits for an interrupt request, bit 3 PEC COUNT 01h->00h leaves IR set
       (UM table 5-5) and INC 11b acts as 10b */
    int strict, idle, pend_trap, in_trap;
```

**Change 2.** After:
```c
static Cpu *g;
```
insert:
```c
/* memory map (Flash Suite addition): Volvo ME7.0.1 default = flash at 0, external RAM 0x300000-0x31FFFF;
   Audi ME7.5 (360101) = flash at 0x800000 (low 64 KB also seen at 0), external RAM 0x380000-0x387FFF */
static uint32_t g_fb = 0, g_eb = 0x300000, g_es = 0x20000;
/* optional byte-wide device window on a chip select (ME7.5: CC650 on CS2 at 0x480000, 4 KB): plain bytes, preset from Python */
static uint32_t g_db = 0xFFFFFFFF, g_ds = 0; static uint8_t g_dev[0x1000];
/* C167CS on-chip XRAM 6 KB at 00'C000-00'D7FF (UM 3.3; the 2 KB block E000-E7FF is in iram already).
   Off by default (Volvo map); ME7.5 360101's flash loader runs code there. Stored in iram[] at the same address. */
static uint32_t g_xlo = 0, g_xhi = 0;
/* OPEN QUESTION (ME7.5 360101 flash loader): boot-block code at segment 0 (0x50D0-0x52EC) runs while the flash chip is in
   autoselect (ID) mode. A real chip would then return ID codes, not code, so either segment 0 is not the flash chip during
   programming or this path does not run on the car. g_seg0_plain = 1 keeps segment-0 reads as array data (what the Python
   model does) until that is settled. Off by default. */
static int g_seg0_plain = 0;
#define XR6(c, a) ((a) >= g_xlo && (a) < g_xhi && ((c)->iram[0xF025] & 0x08) && ((c)->iram[0xFF12] & 0x04))   /* XPERCON.XPER11 and SYSCON.XPEN (UM 9.?) */
```

**Change 3.** Replace:
```c
        { uint16_t idv; if (fl_id(c, a, &idv)) return (a & 1) ? idv >> 8 : idv & 0xFF; }
```
with:
```c
        if (XR6(c, a)) return c->iram[a];
        { uint16_t idv; if (!g_seg0_plain && fl_id(c, a, &idv)) return (a & 1) ? idv >> 8 : idv & 0xFF; }
```

**Change 4.** Replace:
```c
    if (a < c->flash_size) { uint16_t idv; if (fl_id(c, a, &idv)) return (a & 1) ? idv >> 8 : idv & 0xFF; return c->flash[a]; }
    if (a >= 0x300000 && a < 0x320000) return c->ext[a - 0x300000];
```
with:
```c
    if (a >= g_fb && a - g_fb < c->flash_size) { uint32_t o = a - g_fb; uint16_t idv; if (fl_id(c, o, &idv)) return (o & 1) ? idv >> 8 : idv & 0xFF; return c->flash[o]; }
    if (a >= g_eb && a < g_eb + g_es) return c->ext[a - g_eb];
    if (a - g_db < g_ds) return g_dev[a - g_db];
```

**Change 5.** Replace:
```c
        { uint16_t idv; if (fl_id(c, a, &idv)) return idv; }
```
with:
```c
        if (XR6(c, a)) return c->iram[a] | (c->iram[a + 1] << 8);
        { uint16_t idv; if (!g_seg0_plain && fl_id(c, a, &idv)) return idv; }
```

**Change 6.** Replace:
```c
    if (a < c->flash_size) { uint16_t idv; if (fl_id(c, a, &idv)) return idv; return c->flash[a] | (c->flash[a + 1] << 8); }
    if (a >= 0x300000 && a < 0x320000) { uint32_t o = a - 0x300000; return c->ext[o] | (c->ext[o + 1] << 8); }
```
with:
```c
    if (a >= g_fb && a - g_fb < c->flash_size) { uint32_t o = a - g_fb; uint16_t idv; if (fl_id(c, o, &idv)) return idv; return c->flash[o] | (c->flash[o + 1] << 8); }
    if (a >= g_eb && a < g_eb + g_es) { uint32_t o = a - g_eb; return c->ext[o] | (c->ext[o + 1] << 8); }
    if (a - g_db < g_ds) { uint32_t o = a - g_db; return g_dev[o] | (g_dev[(o + 1) % 0x1000] << 8); }
```

**Change 7.** After:
```c
    *lo = a & ~0xFFFFu; *len = 0x10000;
}
```
insert:
```c
static uint32_t g_flog[64][3], g_fln = 0;
```

**Change 8.** After:
```c
    c->flash_writes++;
```
insert:
```c
    g_flog[g_fln & 63][0] = a; g_flog[g_fln & 63][1] = v; g_flog[g_fln & 63][2] = c->fl_mode | c->fl_step << 4; g_fln++;
```

**Change 9.** After:
```c
static void pw8(Cpu *c, uint32_t a, uint8_t v) {
```
insert:
```c
    if (XR6(c, a)) { c->iram[a] = v; return; }
    if ((a & ~1u) == 0xF024 && g_xhi && (c->iram[0xFF12] & 0x04)) return;   /* XPERCON locked while SYSCON.XPEN = 1 (UM 9.?) */
```

**Change 10.** Replace:
```c
    if (a >= 0x300000 && a < 0x320000) { c->ext[a - 0x300000] = v; return; }
    if (a < c->flash_size) { fl_write(c, a, v, 0); return; }
```
with:
```c
    if (a >= g_eb && a < g_eb + g_es) { c->ext[a - g_eb] = v; return; }
    if (a - g_db < g_ds) { g_dev[a - g_db] = v; return; }
    if (a >= g_fb && a - g_fb < c->flash_size) { fl_write(c, a - g_fb, v, 0); return; }
```

**Change 11.** After:
```c
static void pw16(Cpu *c, uint32_t a, uint16_t v) {
    a &= ~1u;
```
insert:
```c
    if (XR6(c, a)) { c->iram[a] = v & 0xFF; c->iram[a + 1] = v >> 8; return; }
    if (a == 0xF024 && g_xhi && (c->iram[0xFF12] & 0x04)) return;             /* XPERCON locked while SYSCON.XPEN = 1 */
```

**Change 12.** Replace:
```c
    if (a >= 0x300000 && a < 0x320000) { uint32_t o = a - 0x300000; c->ext[o] = v & 0xFF; c->ext[o + 1] = v >> 8; return; }
    if (a < c->flash_size) { fl_write(c, a, v, 1); return; }
```
with:
```c
    if (a >= g_eb && a < g_eb + g_es) { uint32_t o = a - g_eb; c->ext[o] = v & 0xFF; c->ext[o + 1] = v >> 8; return; }
    if (a - g_db < g_ds) { uint32_t o = a - g_db; g_dev[o] = v & 0xFF; g_dev[(o + 1) % 0x1000] = v >> 8; return; }
    if (a >= g_fb && a - g_fb < c->flash_size) { fl_write(c, a - g_fb, v, 1); return; }
```

**Change 13.** After:
```c
    pw16(c, sp, v);
```
insert:
```c
    if ((c->strict & 1) && !c->in_trap && sp < r16i(c, STKOV)) c->pend_trap |= 0x4000;    /* STKOF */
```

**Change 14.** After:
```c
    w16i(c, SPR, (sp + 2) & 0xFFFF);
```
insert:
```c
    if ((c->strict & 1) && ((sp + 2) & 0xFFFF) > r16i(c, STKUN)) c->pend_trap |= 0x2000;   /* STKUF */
```

**Change 15.** After:
```c
static void raise_trap(Cpu *c, int num, int ilvl) {
    uint16_t p = psw(c);
```
insert:
```c
    c->in_trap = 1;
```

**Change 16.** After:
```c
    c->ext_count = 0;
```
insert:
```c
    c->in_trap = 0;
```

**Change 17.** After:
```c
    c->in_trap = 0;
}
```
insert:
```c
/* hardware trap (UM 5.9): flag in TFR (0xFFAC), PSW/CSP/IP pushed, CPU level 15 */
static void hw_trap(Cpu *c, uint16_t flag, int num) {
    w16i(c, 0xFFAC, r16i(c, 0xFFAC) | flag);
    raise_trap(c, num, 15);
}
static int protected_ok(int op, int b1, uint32_t w2) { return b1 == (~op & 0xFF) && w2 == (uint32_t)(op | op << 8); }
```

**Change 18.** After:
```c
    uint32_t ph = base | pc;
```
insert:
```c
    if ((c->strict & 2) && (pc & 1)) { hw_trap(c, 0x0002, 0x0A); return 0; }      /* ILLINA: IP pushed = odd target */
```

**Change 19.** Replace:
```c
    case 0xA5: case 0xA7: case 0x87: break;
    case 0xB5: c->einit = 1; break;
```
with:
```c
    case 0xA5: case 0xA7: case 0x87: case 0xB5:
        if ((c->strict & 2) && !protected_ok(op, b1, w2)) { c->ip = pc; hw_trap(c, 0x0008, 0x0A); return 0; }   /* PRTFLT */
        if (op == 0xB5) c->einit = 1;
        if (op == 0x87 && (c->strict & 4)) c->idle = 1;
        break;
```

**Change 20.** After:
```c
    case 0xB7:
```
insert:
```c
        if ((c->strict & 2) && !protected_ok(op, b1, w2)) { c->ip = pc; hw_trap(c, 0x0008, 0x0A); return 0; }
```

**Change 21.** After:
```c
    default:
```
insert:
```c
        if (c->strict & 2) { c->ip = pc; hw_trap(c, 0x0080, 0x0A); return 0; }   /* UNDOPC: IP pushed = this instruction */
```

**Change 22.** After:
```c
        if (c->ext_count == 0) { c->ext_kind = 0; c->ext_esfr = 0; }
    }
```
insert:
```c
    if (c->pend_trap) {                        /* class A: overflow before underflow (UM table 5-2) */
        uint16_t f = c->pend_trap; c->pend_trap = 0;
        if (f & 0x4000) hw_trap(c, 0x4000, 0x04); else hw_trap(c, 0x2000, 0x06);
    }
```

**Change 23.** After:
```c
    int bwt = cc & 0x100, inc = (cc >> 9) & 3;
```
insert:
```c
    if ((c->strict & 8) && inc == 3) { inc = 2; cc = (cc & ~0x0600) | 0x0400; w16i(c, pecc, cc); }   /* UM: 11b changed to 10b */
```

**Change 24.** Replace:
```c
        if (count == 0) return 0;
```
with:
```c
        if (count == 0) {
            if (c->strict & 8) return 2;       /* UM table 5-5: request flag stays set -> normal interrupt next arbitration */
            return 0;
        }
```

**Change 25.** After:
```c
static void service(Cpu *c) {
```
insert:
```c
    if (c->idle) {                              /* IDLE ends on any interrupt request (UM 20.1) */
        for (int i = 0; i < NIC; i++) if ((c->iram[IC_ADDR[i]] & 0xC0) == 0xC0) { c->idle = 0; break; }
    }
```

**Change 26.** Replace:
```c
        if (pec(c, ch)) return;
```
with:
```c
        int pr = pec(c, ch);
        if (pr == 2) { c->iram[IC_ADDR[best]] |= 0x80; return; }
        if (pr) return;
```

**Change 27.** After:
```c
EXPORT void cpu_soft_reset(Cpu *c) { soft_reset(c); }
```
insert:
```c
EXPORT int cpu_step1(Cpu *c) { g = c; return step(c); }   /* one instruction, no peripheral tick (lockstep tests) */
EXPORT void cpu_set_ip(Cpu *c, uint32_t ip) { c->ip = ip & 0xFFFF; }
EXPORT int cpu_ext_pending(Cpu *c) { return c->ext_count; }
EXPORT void cpu_set_strict(Cpu *c, int mask) { c->strict = mask; }
/* an external edge on a port pin that is also a CAPCOM input (e.g. ME7.5 monitoring-module reply on P2.5 / CC5) */
EXPORT void cpu_pin_edge(Cpu *c, int port, int bits, int high, uint32_t cc_mask) { set_pin(c, port % 6, bits, high); capture(c, cc_mask, !high); }
EXPORT int cpu_idle(Cpu *c) { return c->idle; }
EXPORT uint32_t cpu_flog(int i, int f) { return g_flog[i & 63][f]; }
EXPORT uint32_t cpu_flog_n(void) { return g_fln; }
EXPORT int cpu_fl_mode(Cpu *c) { return c->fl_mode; }
EXPORT void cpu_set_seg0_plain(int on) { g_seg0_plain = on; }
EXPORT void cpu_set_xram(uint32_t lo, uint32_t hi) { g_xlo = lo; g_xhi = hi > 0xE000 ? 0xE000 : hi; }   /* C167CS: 0xC000, 0xE000 (8 KB window, 6 KB RAM); live only while XPERCON.XPER11 and SYSCON.XPEN are set */
EXPORT void cpu_set_dev(uint32_t base, uint32_t size) { g_db = base; g_ds = size > 0x1000 ? 0x1000 : size; }
EXPORT uint8_t *cpu_dev(void) { return g_dev; }
EXPORT void cpu_set_map(uint32_t flash_base, uint32_t ext_base, uint32_t ext_size) { g_fb = flash_base; g_eb = ext_base; g_es = ext_size > 0x20000 ? 0x20000 : ext_size; }
```

**Change 28.** Replace:
```c
        for (int i = 0; i < CHUNK; i++) {
```
with:
```c
        for (int i = 0; i < CHUNK && !c->idle; i++) {
```
"""



def parse(md):
    sec = md.split("## 9.", 1)[1]
    parts = re.split(r"\*\*Change (\d+)\.\*\* ", sec)[1:]
    edits = []
    for i in range(0, len(parts), 2):
        n, body = int(parts[i]), parts[i + 1]
        blocks = re.findall(r"```c\n(.*?)```", body, re.S)
        kind = "after" if body.startswith("After") else "replace" if body.startswith("Replace") else None
        if kind is None or len(blocks) != 2:
            raise SystemExit(f"Change {n}: cannot parse ({kind}, {len(blocks)} code blocks)")
        edits.append((n, kind, blocks[0], blocks[1]))
    return edits


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    force = "--force" in sys.argv
    if len(args) == 1:
        md, core = EDITS_MD, args[0]
    elif len(args) == 2:
        md, core = open(args[0], encoding="utf-8").read().replace("\r\n", "\n"), args[1]
    else:
        raise SystemExit(__doc__)
    args = [None, core]
    raw = open(args[1], "rb").read()
    md5 = hashlib.md5(raw).hexdigest()
    print(f"base {args[1]}: {len(raw)} bytes, MD5 {md5}")
    if md5 != BASE_MD5 and not force:
        raise SystemExit(f"MD5 is not the one Flash Suite edited ({BASE_MD5}). Stopping (use --force to try anyway).")
    crlf = b"\r\n" in raw
    src = raw.decode("latin-1").replace("\r\n", "\n")
    edits = parse(md)
    print(f"{len(edits)} edits parsed")
    if [e[0] for e in edits] != list(range(1, len(edits) + 1)):
        raise SystemExit("edits are not numbered 1..N in order")
    cur, failed = 0, []
    for n, kind, anchor, new in edits:
        pos = src.find(anchor, cur)
        how = "forward"
        if pos < 0:
            if src.count(anchor) != 1:
                failed.append(f"Change {n}: anchor found {src.count(anchor)} times")
                continue
            pos, how = src.find(anchor), "whole file"
        if kind == "after":
            at = pos + len(anchor)
            src = src[:at] + new + src[at:]
            cur = at + len(new)
        else:
            src = src[:pos] + new + src[pos + len(anchor):]
            cur = pos + len(new)
        print(f"  Change {n:2d} {kind:7s} ok ({how})")
    if failed:
        print("\n".join(failed))
        raise SystemExit("not written: some edits failed")
    out = src.replace("\n", "\r\n") if crlf else src
    out = out.encode("latin-1")
    print(f"result: {len(out)} bytes, MD5 {hashlib.md5(out).hexdigest()}")
    if dry:
        print("dry run: nothing written")
        return
    shutil.copyfile(args[1], args[1] + ".before_flashsuite")
    open(args[1], "wb").write(out)
    print(f"written; backup at {args[1]}.before_flashsuite. Next: build_core.bat, then the regression.")


if __name__ == "__main__":
    main()
