@echo off
rem Antler test 2 of 5: 20KSHJ on the ME7 Emulator cable, engine idling.
rem Leave this window open while Antler runs. Keys in this window: e = engine on/off,
rem 0-9 = pedal, w = pull 2000-6500 rpm, h = help. Close the window when done.
title ME7 Emulator - 20KSHJ
if exist "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\20-series\20KSHJ\GCKSPVD0 - B5244LT AUT US AWD\Probable (2 cars)\MasonStock02XC70.bin" goto run
echo File not found: "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\20-series\20KSHJ\GCKSPVD0 - B5244LT AUT US AWD\Probable (2 cars)\MasonStock02XC70.bin"
pause
exit /b 1
:run
call "%~dp0..\vj2534\run_server_engine.bat" "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\20-series\20KSHJ\GCKSPVD0 - B5244LT AUT US AWD\Probable (2 cars)\MasonStock02XC70.bin"
