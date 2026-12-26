@echo off
rem Puts the flash file back in the emulated ECU: forgets everything written to it (flash and EEPROM).
if exist "%~dp0state\flash.bin" del "%~dp0state\flash.bin"
if exist "%~dp0state\eeprom.bin" del "%~dp0state\eeprom.bin"
if exist "%~dp0state\source.txt" del "%~dp0state\source.txt"
echo Emulated ECU reset: it starts from the file in ecu\ again.
pause
