# ME9 definition check (15 Dec 2026)

Scripts used for ME9_Logging_Library\ME9_definitions_check_2026-12-15.md. They read the bins
through `enginerun.programs()` and the XDFs from Sanders_Auto_XDF_Picker\XDF_definitions, and
keep their intermediate files in %TEMP%\me9probe (the scripts in this folder are run from a copy
there: `fmap*.py` one level up, the rest in `xdf\`).

1. `fmapall.py` - flash data-read map of each program over key-on + an engine run (C core
   `cpu_fmap`; the checksum loops are found and excluded automatically) -> `fmap_<prog>.pkl`.
2. `check.py` - every XDF object: code reference (`refs.py`: r2-relative, lis/addi, base
   registers, 32-bit pointers), read in the run, record header (counts before axes), map
   orientation (the lookup indexes data as first-axis * count2 + second-axis).
3. `fullpass.py` - every object ported from the other 7 programs by code matching (`port.py`,
   `porttab.py`: unique masked instruction window at the code that references it), with a
   structural check of the record at the new place -> agree / conflict / missing.
4. `select.py` + `apply.py` - the evidence rules for fixes and additions, and the XDF edits;
   `rebuild.py` re-embeds the XDFs in the picker; `pages.py` checks the tool pages.
5. `idcheck.py` - identifier-based logging files against each program's PID table and the
   engine-run write map (`enginerun.py --dump`).
