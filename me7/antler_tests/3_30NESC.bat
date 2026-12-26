@echo off
rem Antler test 3 of 5: 30NESC on the ME7 Emulator cable, engine idling.
rem Leave this window open while Antler runs. Keys in this window: e = engine on/off,
rem 0-9 = pedal, w = pull 2000-6500 rpm, h = help. Close the window when done.
title ME7 Emulator - 30NESC
if exist "D:\Foundation\ECU_File_Archive\Flash Bins\30-series\30NESC\S0NEEVD0 - B6294S AUT EU BLDC\29F800BB.bin" goto run
echo File not found: "D:\Foundation\ECU_File_Archive\Flash Bins\30-series\30NESC\S0NEEVD0 - B6294S AUT EU BLDC\29F800BB.bin"
pause
exit /b 1
:run
call "%~dp0..\vj2534\run_server_engine.bat" "D:\Foundation\ECU_File_Archive\Flash Bins\30-series\30NESC\S0NEEVD0 - B6294S AUT EU BLDC\29F800BB.bin"
