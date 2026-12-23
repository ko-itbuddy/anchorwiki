@echo off
rem The same as the file "anc" beside it, for Windows.
setlocal
for /f "delims=" %%P in ('uv python find --system --no-project --no-config --no-python-downloads ">=3.11" 2^>nul') do if exist "%%P" ("%%P" -I -X utf8 "%~dp0anc.py" %* & exit /b)
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && (py -3 -I -X utf8 "%~dp0anc.py" %* & exit /b)
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && (python -I -X utf8 "%~dp0anc.py" %* & exit /b)
echo AnchorWiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/). 1>&2
exit /b 1
