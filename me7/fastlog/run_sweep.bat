@echo off
rem Fast-logger sweep: all named scenarios + randomised stress runs, one process per core.
cd /d "%~dp0"
set STRESS=%1
if "%STRESS%"=="" set STRESS=200
python fastlog_sweep.py --jobs %NUMBER_OF_PROCESSORS% --stress %STRESS% > sweep_output.txt 2>&1
type sweep_output.txt | findstr /b "FAIL"
type sweep_output.txt | findstr "passed"
pause
