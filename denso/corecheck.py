"""Is the native SH-2A core (sh2acore.dll) built?

The denso core-tier tests that drive the real C CPU -- sh2a_selftest and the
restyling-SBL tests (via sh7254.Chip -> sh2afast.CSH2A) -- need sh2acore.dll. On
a clean clone / CI where it has not been built yet, they degrade to a clean SKIP
instead of crashing with a ctypes OSError, so the core tier's "runs anywhere"
claim stays true. Build the core with denso/build_sh2acore.bat. (test_ppc and the
default test_sh2_manual use pure-Python cores and need nothing here.)

A DLL that is present but broken (wrong arch, stale ABI) is NOT treated as
absent: missing() only reports a file that is not there, so a genuinely broken
build still fails loudly at load rather than hiding as a skip.
"""
import os

_DENSO = os.path.dirname(os.path.abspath(__file__))


def missing():
    """Return a SKIP reason if the native SH-2A core DLL is absent, else ''.

    Mirrors sh2afast's own path resolution (SH2ACORE_DLL env override joined to
    the denso/ directory) so it reports exactly the file the core would load."""
    name = os.environ.get('SH2ACORE_DLL', 'sh2acore.dll')
    if os.path.exists(os.path.join(_DENSO, name)):
        return ''
    return 'native SH-2A core (%s) not built -- run denso/build_sh2acore.bat' % name
