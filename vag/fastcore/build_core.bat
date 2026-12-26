@echo off
rem Builds c167core.dll (the shared C167 core, ME7/ME7.5) with the Visual Studio compiler
rem (same toolchain as the Volvo cores and Antler). Picks x64 or x86 to match the Python that
rem will load the DLL. Upstream Flash Suite builds this with zig; this is the local MSVC path.
cd /d "%~dp0"

set "ARCH=x64"
for /f %%b in ('python -c "import struct;print(struct.calcsize('P')*8)" 2^>nul') do if "%%b"=="32" set "ARCH=x86"
echo Python bitness target: %ARCH%

where cl >nul 2>nul
if not errorlevel 1 goto :compile

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto :novs
set "VSINSTALL="
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSINSTALL=%%i"
if not defined VSINSTALL goto :novs
echo Visual Studio: %VSINSTALL%
call "%VSINSTALL%\Common7\Tools\VsDevCmd.bat" -arch=%ARCH% -host_arch=x64 >nul

:compile
cl /nologo /O2 /LD c167core.c /Fe:c167core.dll
if errorlevel 1 goto :fail
del c167core.obj c167core.lib c167core.exp 2>nul
echo Built c167core.dll (%ARCH%)
exit /b 0

:novs
echo Visual Studio with C++ tools not found.
:fail
echo BUILD FAILED
exit /b 1
