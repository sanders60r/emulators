@echo off
rem Starts an emulated ME9 engine ECU (me9\vcar.py) behind the same "ME7 Emulator" cable, on port 34535,
rem engine idling at 800 rpm, so an ME7 server (port 34534) can run beside it. Give the ME9 image.
rem Then start Antler (private build) with run_antler_me9.bat, which points the cable at this port.
rem P1 images (P010xxxx) get a P1 VIN from the virtual CEM; 3X25T00 keeps the P2 one.
setlocal
if "%~1"=="" (echo Give the ME9 image: run_server_me9.bat "path\to\image.bin" & pause & exit /b 1)
pushd "%~dp0\.."
python vj2534\server.py --ecu me9 "%~f1" --engine --rpm 800 --port 34535 %2 %3 %4 %5
popd
pause
