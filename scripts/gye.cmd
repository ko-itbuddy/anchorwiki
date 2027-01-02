@echo off
rem The same as the file "gye" beside it, for Windows.
setlocal DisableDelayedExpansion
set "PYTHONUTF8=1"
set "ERRORLEVEL="
set "NoDefaultCurrentDirectoryInExePath=1"

rem Keep only drive-absolute and UNC folders. In particular, C:tools and \tools are relative.
set "remaining=%PATH:"=%"
set "full_path="
:path_entry
set "folder="
for /f "tokens=1,* delims=;" %%D in ("%remaining%") do (
    set "folder=%%D"
    set "remaining=%%E"
)
if not defined folder goto :path_ready
if "%folder:~1,2%"==":\" set "full_path=%full_path%;%folder%"
if "%folder:~1,2%"==":/" set "full_path=%full_path%;%folder%"
if "%folder:~0,2%"=="\\" set "full_path=%full_path%;%folder%"
if "%folder:~0,2%"=="//" set "full_path=%full_path%;%folder%"
if defined remaining goto :path_entry
:path_ready
if not defined full_path goto :missing_python
set "PATH=%full_path:~1%"

set "python="
set "version="
set "uv="
pushd "%~dp0" || exit /b 1
for %%P in (uv.exe) do set "uv=%%~$PATH:P"
if defined uv call :find_uv_python
if not defined python for %%P in (py.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P" && set "version=-3"
if not defined python for %%P in (python.exe) do if not "%%~$PATH:P"=="" "%%~$PATH:P" -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "python=%%~$PATH:P"
if not defined python if defined uv "%uv%" python install 3.13 >nul 2>nul && call :find_uv_python
popd
if not defined python goto :missing_python
if defined GUNGYE_WIKI_SAY_PYTHON goto :say_python
"%python%" %version% -I -X utf8 "%~dp0gye.py" --gye-cmd %* & call exit /b %%errorlevel%%
rem One line, because an update replaces this file while it runs and cmd.exe reads on at the same byte of the new one; the spare line below runs only when an odd quote in the arguments handed the rest of this line to Python.
exit /b %errorlevel%

:say_python
rem For gye.ps1, which passes the user's arguments itself: the Python found and the PATH kept, said by that Python.
"%python%" %version% -I -X utf8 -c "import os, sys; print(sys.executable); print(os.environ['PATH'])" & call exit /b %%errorlevel%%

:find_uv_python
rem Let the child expand the executable path once. No user arguments enter this command.
for /f "delims=" %%P in ('if defined uv "%%uv%%" python find --no-project --no-config --no-python-downloads ">=3.11" 2^>nul') do if exist "%%P" set "python=%%P"
exit /b

:missing_python
echo Gungye Wiki needs Python 3.11 or newer, or uv. See https://docs.astral.sh/uv/ 1>&2
exit /b 1
