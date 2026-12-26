@echo off
rem Antler test 5 of 5: 50QKHJ on the ME7 Emulator cable, engine idling.
rem Leave this window open while Antler runs. Keys in this window: e = engine on/off,
rem 0-9 = pedal, w = pull 2000-6500 rpm, h = help. Close the window when done.
title ME7 Emulator - 50QKHJ
if exist "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QKHJ\E2QKG - B5254LT AUT FWD US EVAP2\v70 stock.bin" goto run
echo File not found: "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QKHJ\E2QKG - B5254LT AUT FWD US EVAP2\v70 stock.bin"
pause
exit /b 1
:run
call "%~dp0..\vj2534\run_server_engine.bat" "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QKHJ\E2QKG - B5254LT AUT FWD US EVAP2\v70 stock.bin"
