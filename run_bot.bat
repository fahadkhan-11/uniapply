@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Python\bin\python.exe"

echo Running Apply-for-Universities Bot (Scholarships + Professors + Custom Emails)...
"%PY_EXE%" "%SCRIPT_DIR%bot.py" scan --open %*
endlocal
