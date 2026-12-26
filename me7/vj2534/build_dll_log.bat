@echo off
cd /d "%~dp0"
call build_dll.bat > build_dll_log.txt 2>&1
echo exit=%errorlevel% >> build_dll_log.txt
