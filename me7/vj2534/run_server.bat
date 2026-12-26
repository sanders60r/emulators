@echo off
rem Starts the emulated ECM behind the "ME7 Emulator" J2534 cable. Leave this window open
rem while Antler uses the cable. Optional: an ECU file (full path, or a name relative to the
rem folder you run this from); key on, engine off.
setlocal
set "BIN="
if not "%~1"=="" if exist "%~1" set "BIN=%~f1"
pushd "%~dp0\.."
if defined BIN (python vj2534\server.py "%BIN%") else (python vj2534\server.py %*)
popd
pause
