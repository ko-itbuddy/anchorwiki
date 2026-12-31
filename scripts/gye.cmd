@echo off
rem The same as the file "gye" beside it, for Windows.
setlocal
set "PYTHONUTF8=1"
rem The open folder may be a stranger's, and cmd looks for a program there first. A relative entry of PATH leads there
rem too: so we look from our own folder, and start what was found by its full path.
set "NoDefaultCurrentDirectoryInExePath=1"
set "python="
set "version="
set "uv="
pushd "%~dp0"
for /f "delims=" %%P in ('uv python find --no-project --no-config --no-python-downloads ">=3.11" 2^>nul') do if exist "%%P" set "python=%%P"
if not defined python for %%P in (py.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P" && set "version=-3"
if not defined python for %%P in (python.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P"
if not defined python for %%P in (uv.exe) do if not "%%~$PATH:P"=="" set "uv=%%~$PATH:P"
if not defined python if defined uv "%uv%" python install 3.13 >nul 2>nul
if not defined python if defined uv for /f "delims=" %%P in ('uv python find --no-project --no-config --no-python-downloads ">=3.11" 2^>nul') do if exist "%%P" set "python=%%P"
popd
if defined python "%python%" %version% -I -X utf8 "%~dp0anc.py" %* & exit /b
echo Gungye Wiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/). 1>&2
exit /b 1
