Antler on the ME7 Emulator: one build per family
=================================================
Run the .bat files in order (1 to 5). Each starts the emulated ECU with that build's stock file
and the engine idling. Close the server window before starting the next one.

In Antler (private build), for each one:
 1. Cable: ME7 Emulator. Platform: P2. Press Detect.
    Check: "Car Detected!", the Software box shows the build name, a log file (XML) is loaded,
    and the dash clock line appears in the status bar.
 2. Diagnostics: read the ECM codes. Expect none (or "test not completed" only).
    Other modules time out, about 1 s each: that is normal, there are none.
 3. Logging: start logging, let it run about 1 minute.
    Check: samples per second is shown (about 7), rpm idles 650-900, coolant ~90 C, load and
    boost look sane. In the server window press w for a pull to 6500 rpm and watch rpm and
    boost rise. Stop logging.
 4. Optional, Read: in the server window press e (engine off), then Read / Flash -> Read.
    Takes about 2 minutes. (Flash is already proven by the script, no need.)
 5. Press Send report, close the server window, next .bat.

If something fails, press Send report straight away and keep the server window text.
