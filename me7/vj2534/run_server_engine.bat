@echo off
rem Starts the emulated ECM with the engine idling (for logging), behind the "ME7 Emulator" cable.
rem Optional: an ECU file (full path, or a name relative to the folder you run this from).
setlocal
set "BIN="
if not "%~1"=="" if exist "%~1" set "BIN=%~f1"
pushd "%~dp0\.."
if defined BIN (python vj2534\server.py --engine "%BIN%") else (python vj2534\server.py --engine %*)
popd
pause
