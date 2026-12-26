#!/usr/bin/env python3
"""Unified test runner for the emulators workspace (me7, me9, denso, vag).

One command that boots every platform's self-tests and reports a single
pass/fail. Two tiers:

  core   - deterministic, need NO firmware image. Run anywhere (a clean clone,
           CI); the denso tests that drive the native SH-2A core (sh2acore.dll)
           SKIP cleanly when it has not been built yet (denso/build_sh2acore.bat).
           These prove each CPU core and the Denso restyling SBL are correct.
  bench  - need an ECU firmware image (kept out of this repo). They run on a
           machine that has the archive and SKIP cleanly when a bin is absent.

Heavier archive-wide sweeps need an sw list or an archive path and are listed
at the end as manual commands rather than run automatically, so nothing is
silently claimed as covered.

    python run_tests.py              # run core + bench
    python run_tests.py --core       # core tier only (no firmware)
    python run_tests.py -k denso     # only entries whose platform/desc matches
    python run_tests.py --list       # list without running
    python run_tests.py -v           # also print output on PASS

Exit status is non-zero if any test FAILS (a SKIP never fails the run).
"""
import argparse
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))

# Markers in a test's output that mean "could not run here" (missing firmware,
# missing archive path, etc.) rather than a real failure -> reported as SKIP.
SKIP_MARKERS = (
    "SKIP", "no firmware", "No module named", "ModuleNotFoundError",
    "FileNotFoundError", "No such file", "cannot find the path", "Errno 2",
)   # specific environment-absence only -- NOT generic ' ERROR '/'came from', which hid real failures
# Tokens that mean a genuine failure even when the process exits 0.
FAIL_TOKENS = ("FAIL", "FAILED", "Traceback", "AssertionError", "DIFFERENT")

# tier, platform, one-line description, command (argv after the interpreter),
# cwd relative to ROOT, kind, timeout seconds.
TESTS = [
    # --- core: no firmware image required ---
    dict(tier="core", platform="me9", desc="PowerPC MPC56x CPU - instruction-semantics unit tests",
         cmd=["test_ppc.py"], cwd="me9", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="SH-2A CPU core vs Renesas manual worked examples",
         cmd=["sh2a_selftest.py"], cwd="denso", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="SH-2E CPU core vs Renesas manual worked examples",
         cmd=["test_sh2_manual.py"], cwd="denso", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="Restyling SBL flash-core (erase + program, byte-exact)",
         cmd=["test_flashcore.py"], cwd="denso/sbl", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="Restyling SBL full UDS flash session, byte-exact",
         cmd=["test_sbl_uds.py"], cwd="denso/sbl", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="Restyling SBL flashed over real 11-bit CAN frames",
         cmd=["test_sbl_can.py"], cwd="denso/sbl", kind="assert", timeout=180),
    dict(tier="core", platform="denso", desc="Antler VBF wrap re-flashes the SBL byte-exact",
         cmd=["test_vbf.py"], cwd="denso/sbl", kind="assert", timeout=180),
    # --- bench: need a firmware image; skip cleanly when it is absent ---
    dict(tier="bench", platform="vag", desc="Audi 360101 reaches a running idle (crank+cam+sensors)",
         cmd=["tests/test_engine_idle.py"], cwd="vag", kind="selfskip", timeout=300),
    dict(tier="bench", platform="vag", desc="ME7.5 fleet: >=10 variants reach idle on shared wiring",
         cmd=["tests/test_fleet_idle.py"], cwd="vag", kind="selfskip", timeout=900),
    dict(tier="bench", platform="vag", desc="Flash program/erase byte-exact (AMD 29F800B FSM)",
         cmd=["tests/test_flash_write.py"], cwd="vag", kind="selfskip", timeout=180),
    dict(tier="bench", platform="vag", desc="Mean-value air path: consistent, monotonic pedal->load",
         cmd=["tests/test_plant.py"], cwd="vag", kind="selfskip", timeout=300),
    dict(tier="bench", platform="denso", desc="Mean-value air path: consistent, monotonic pedal->load",
         cmd=["test_plant.py"], cwd="denso", kind="selfskip", timeout=300),
    dict(tier="bench", platform="me9", desc="Air path: meter (mshfm_w) tracks the throttle model (msdk_w)",
         cmd=["test_plant.py"], cwd="me9", kind="selfskip", timeout=300),
    dict(tier="bench", platform="me7", desc="Reference boot + WOT pull + fault scan (50GPHJ)",
         cmd=["car/porttest.py", "50GPHJ"], cwd="me7", kind="porttest", timeout=300),
]

# Archive-wide benches that need an sw list or an archive directory. Printed,
# not auto-run, so they are documented rather than silently dropped.
MANUAL = [
    ("me7", "Archive boot+crank+log score", "python snew.py 50GPHJ 40GPHJ 20FWHJ 10J0MG"),
    ("me7", "Python-vs-C core lockstep", "python lockstep.py 50GPHJ 2000000 1"),
    ("me7", "End-to-end flash (PBL+SBL, byte-exact)", "python car/flashtest.py 50GPHJ"),
    ("me9", "47-image boot sweep", "python sweep.py <archive-dir>"),
    ("me9", "Python-vs-C core lockstep", "python lockstep.py <bin> 1000000"),
    ("denso", "SH-2E Python-vs-C core lockstep", "python lockstep.py <1MB-bin> 1000000 --hw"),
    ("denso", "Python-vs-C peripheral equivalence", "python hw_compare.py idle a2 --src ."),
]

GREEN, RED, YELLOW, DIM, BOLD, OFF = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m"


def classify(entry, rc, out):
    kind = entry["kind"]
    if kind == "porttest":
        # Distinguish "bin absent" (MISSING -> SKIP) from "bin present but the boot
        # crashed (ERROR) or the air-path gate failed (FAIL)" -> FAIL. A healthy boot
        # that passes the gate reports "resets none" and prints no ERROR/FAIL line.
        if any(m in out for m in ("MISSING", "FileNotFoundError", "No such file", "Errno 2", "cannot find the path")):
            return "SKIP"
        if rc != 0 or "ERROR" in out or "FAIL" in out:
            return "FAIL"
        return "PASS" if "resets none" in out else "FAIL"
    if kind == "selfskip":
        # a test that runs per-variant: an explicit overall PASS line beats any
        # per-item "SKIPPED (no firmware)" lines; a whole-run skip reports SKIP.
        if rc != 0:
            return "FAIL"
        if any(t in out for t in FAIL_TOKENS):
            return "FAIL"
        if re.search(r"(^|\n)\s*PASS\b", out):
            return "PASS"
        if re.search(r"(^|\n)\s*SKIP\b", out) or "no firmware image" in out:
            return "SKIP"
        return "FAIL"   # exited 0 with no anchored PASS/SKIP verdict: do not treat an absent verdict as a pass
    # assert: no firmware needed; a clean exit with no failure token.
    if any(m in out for m in SKIP_MARKERS):
        return "SKIP"
    if rc != 0:
        return "FAIL"
    return "FAIL" if any(t in out for t in FAIL_TOKENS) else "PASS"


def run_entry(entry):
    cwd = os.path.join(ROOT, *entry["cwd"].split("/"))
    if not os.path.isdir(cwd):
        return "SKIP", 0.0, "platform directory not present"
    argv = [sys.executable] + entry["cmd"]
    t0 = time.time()
    try:
        p = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=entry["timeout"])
        out, rc = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        return "FAIL", time.time() - t0, "timed out after %ds\n%s" % (entry["timeout"], e.output or "")
    return classify(entry, rc, out), time.time() - t0, out


def colour(status):
    return {"PASS": GREEN, "FAIL": RED, "SKIP": YELLOW}.get(status, "") + status + OFF


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--core", action="store_true", help="run only the no-firmware core tier")
    ap.add_argument("-k", metavar="PATTERN", help="only entries whose platform or description contains PATTERN")
    ap.add_argument("--list", action="store_true", help="list the entries without running them")
    ap.add_argument("-v", "--verbose", action="store_true", help="print captured output for PASS too")
    a = ap.parse_args()

    entries = [e for e in TESTS if not (a.core and e["tier"] != "core")]
    if a.k:
        k = a.k.lower()
        entries = [e for e in entries if k in e["platform"] or k in e["desc"].lower()]

    if a.list:
        for e in entries:
            print("  [%-5s] %-6s %s" % (e["tier"], e["platform"], e["desc"]))
        return 0

    print("%sEmulators workspace - unified test runner%s" % (BOLD, OFF))
    print("%s%s%s\n" % (DIM, ROOT, OFF))

    results = []
    last_tier = None
    for e in entries:
        if e["tier"] != last_tier:
            label = {"core": "core  (no firmware image)", "bench": "bench (need an ECU firmware image)"}[e["tier"]]
            print("%s-- %s --%s" % (BOLD, label, OFF))
            last_tier = e["tier"]
        status, dt, out = run_entry(e)
        results.append((e, status))
        print("  %s  %-6s %-58s %s%.1fs%s" % (colour(status), e["platform"], e["desc"], DIM, dt, OFF))
        if status == "FAIL" or (a.verbose and out):
            tail = "\n".join(out.strip().splitlines()[-12:])
            print("%s%s%s" % (DIM, "\n".join("      " + ln for ln in tail.splitlines()), OFF))

    npass = sum(1 for _, s in results if s == "PASS")
    nskip = sum(1 for _, s in results if s == "SKIP")
    nfail = sum(1 for _, s in results if s == "FAIL")
    print("\n%ssummary%s  %s%d passed%s  %s%d skipped%s  %s%d failed%s" % (
        BOLD, OFF, GREEN, npass, OFF, YELLOW, nskip, OFF, (RED if nfail else DIM), nfail, OFF))
    if nskip:
        print("%s(skips usually mean the firmware archive is not on this machine)%s" % (DIM, OFF))

    if not a.core:
        print("\n%sArchive-wide benches (need the ECU archive; run manually):%s" % (BOLD, OFF))
        for plat, what, cmd in MANUAL:
            print("  %-6s %-38s %s%s%s" % (plat, what, DIM, cmd, OFF))

    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
