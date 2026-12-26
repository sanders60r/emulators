@echo off
rem Antler CPU ROM test on the ME7 Emulator cable: 50GPHJ factory file, key on, engine off.
rem Three runs, one after the other. In each: in Antler pick the "ME7 Emulator" cable,
rem Read card -> CPU ROM -> Read ECU. When Antler shows the result, do an EEPROM read too
rem (it only works if the ECU came back after the CPU ROM read). Then press Ctrl+C in this
rem window and answer N to "Terminate batch job?" to go on to the next run.
title ME7 Emulator - CPU ROM test (50GPHJ)
setlocal
set "BIN=D:\Foundation\ECU_File_Archive\Declared Stock\50GPHJ-M66-R-US-Factory.bin"
set "ROM=D:\Foundation\emulators\vag\antler_tests\irom_7555_360101.bin"
if not exist "%BIN%" (echo File not found: "%BIN%" & pause & exit /b 1)
if not exist "%ROM%" (echo File not found: "%ROM%" & pause & exit /b 1)
pushd "%~dp0.."

echo.
echo ===== Run 1 of 3: processor with no ROM =====
echo Expected in Antler: "identical to the flash boot sector ... no ROM of its own"
echo.
python vj2534\server.py "%BIN%"

echo.
echo ===== Run 2 of 3: processor with an empty ROM (all FF) =====
echo Expected in Antler: "every byte is FF: this processor has no ROM of its own"
echo.
python vj2534\server.py --cpurom FF "%BIN%"

echo.
echo ===== Run 3 of 3: processor with a ROM (the Audi 360101's boot ROM) =====
echo Expected in Antler: "differs from the flash boot sector ... HAS a ROM of its own ... ERCSU"
echo The saved cpurom_*.bin should be identical to:
echo   %ROM%
echo.
python vj2534\server.py --cpurom "%ROM%" "%BIN%"

popd
echo.
echo All three runs done. Send the three cpurom_*.bin files and the result lines.
pause
