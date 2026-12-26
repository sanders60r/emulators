@echo off
rem Starts the private Antler with the "ME7 Emulator" cable pointed at the Denso server (run_server_denso.bat,
rem port 34536). Nothing goes in the registry: the private build loads the cable DLL by path.
setlocal
set "ME7EMU_PORT=34536"
set "EXE="
for %%f in ("D:\Foundation\Antler\build\Antler\Release\Antler-*-private.exe") do set "EXE=%%~f"
if not defined EXE (echo No private Antler build found: run Antler\Antler\private\build_private.bat & pause & exit /b 1)
start "" "%EXE%"
