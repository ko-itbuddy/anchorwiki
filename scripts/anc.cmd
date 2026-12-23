@echo off
rem The same as the file "anc" beside it, for Windows.
setlocal
rem The open folder may be a stranger's, and cmd looks for a program there first. A relative entry of PATH leads there
rem too: so we look from our own folder, and start what was found by its full path.
set "NoDefaultCurrentDirectoryInExePath=1"
set "python="
set "version="
pushd "%~dp0"
for /f "delims=" %%P in ('uv python find --system --no-project --no-config --no-python-downloads ">=3.11" 2^>nul') do if exist "%%P" set "python=%%P"
if not defined python for %%P in (py.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P" && set "version=-3"
if not defined python for %%P in (python.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P"
popd
if defined python "%python%" %version% -I -X utf8 "%~dp0anc.py" %* & exit /b
echo AnchorWiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/). 1>&2
exit /b 1
