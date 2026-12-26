@echo off
rem Antler test 4 of 5: 50QGHJ on the ME7 Emulator cable, engine idling.
rem Leave this window open while Antler runs. Keys in this window: e = engine on/off,
rem 0-9 = pedal, w = pull 2000-6500 rpm, h = help. Close the window when done.
title ME7 Emulator - 50QGHJ
if exist "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QGHJ\CBQGTVD0 - B5244T4 25RT MAN AWD EU\Probable (2 cars)\2004_S60R_stock.bin" goto run
echo File not found: "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QGHJ\CBQGTVD0 - B5244T4 25RT MAN AWD EU\Probable (2 cars)\2004_S60R_stock.bin"
pause
exit /b 1
:run
call "%~dp0..\vj2534\run_server_engine.bat" "D:\Foundation\ECU_File_Archive\Flash Bins\Stock\50-series\50QGHJ\CBQGTVD0 - B5244T4 25RT MAN AWD EU\Probable (2 cars)\2004_S60R_stock.bin"
