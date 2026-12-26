@echo off
cd /d "%~dp0"
call build_core.bat > build_core_log.txt 2>&1
echo exit=%errorlevel% >> build_core_log.txt
