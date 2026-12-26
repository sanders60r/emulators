@echo off
rem Starts an emulated Denso SH7058 ECU (denso\dcar.py) behind the same "ME7 Emulator" cable, on port 34536,
rem key on, engine off. Give the Denso image; for 1E10 add: --pin PF15=1 --pin-at PA13=1@1500000
rem UDS: BH10 on 29-bit 18DA10F1 / 18DAF110, 1E10 on 7E0 / 7E8.
rem 2 MB builds (3E10, 13A200, 13T300) idling: add --engine --rpm 750 (wheel and warm sensors; the
rem immobiliser and its fuel cut are left alone). In Antler pick the "Denso Emulator" cable.
setlocal
if "%~1"=="" (echo Give the Denso image: run_server_denso.bat "path\to\image.bin" [--pin ...] & pause & exit /b 1)
pushd "%~dp0\.."
python vj2534\server.py --ecu denso "%~f1" --port 34536 %2 %3 %4 %5 %6 %7
popd
pause
