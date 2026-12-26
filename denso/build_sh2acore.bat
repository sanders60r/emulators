@echo off
rem Builds sh2acore.dll (the C SH-2A core, SH7254R) with the Visual Studio compiler (same toolchain as Antler).
rem Picks x64 or x86 to match the Python that will load the DLL.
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
if not defined OUT set "OUT=sh2acore.dll"
rem /std:clatest: the fast loop's jumps between handlers must be tail calls; with it cl stops if one is not
cl /nologo /O2 /fp:strict /std:clatest /W3 /LD sh2acore.c /Fe:%OUT%
if errorlevel 1 goto :fail
del sh2acore.obj %OUT:.dll=.lib% %OUT:.dll=.exp% 2>nul
echo Built %OUT% (%ARCH%)
exit /b 0

:novs
echo Visual Studio with C++ tools not found.
:fail
echo BUILD FAILED
exit /b 1
