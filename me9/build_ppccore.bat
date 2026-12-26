@echo off
rem Builds ppccore.dll with the Visual Studio compiler (same toolchain as Antler).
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
if not defined OUT set "OUT=ppccore.dll"
cl /nologo /O2 /fp:precise /LD ppccore.c /Fe:%OUT%
if errorlevel 1 goto :fail
del ppccore.obj %OUT:.dll=.lib% %OUT:.dll=.exp% 2>nul
echo Built %OUT% (%ARCH%)
exit /b 0

:novs
echo Visual Studio with C++ tools not found.
:fail
echo BUILD FAILED
exit /b 1
