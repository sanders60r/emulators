@echo off
rem Builds me7emu_j2534.dll, the J2534 driver for the ME7 emulator. 32-bit, like Antler and
rem every J2534 cable driver it loads. Static runtime (/MT): no extra DLLs needed.
cd /d "%~dp0"

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto :novs
set "VSINSTALL="
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSINSTALL=%%i"
if not defined VSINSTALL goto :novs
call "%VSINSTALL%\Common7\Tools\VsDevCmd.bat" -arch=x86 -host_arch=x64 >nul

cl /nologo /O2 /MT /LD me7emu_j2534.c /Fe:me7emu_j2534.dll /link /DEF:me7emu_j2534.def ws2_32.lib
if errorlevel 1 goto :fail
del me7emu_j2534.obj me7emu_j2534.lib me7emu_j2534.exp 2>nul
rem The same driver under the names the private Antler lists as ME9 Emulator / Denso Emulator: the DLL
rem picks its port from its own file name (me9 -> 34535, denso -> 34536).
copy /y me7emu_j2534.dll me9emu_j2534.dll >nul
copy /y me7emu_j2534.dll densoemu_j2534.dll >nul
echo Built me7emu_j2534.dll, me9emu_j2534.dll, densoemu_j2534.dll (32-bit)
exit /b 0

:novs
echo Visual Studio with C++ tools not found.
:fail
echo BUILD FAILED
exit /b 1
