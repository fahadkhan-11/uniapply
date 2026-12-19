@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Python\bin\python.exe"

echo Stopping any older UniApply Studio server on port 8765...
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }"

echo Starting fresh UniApply Studio Web UI at http://127.0.0.1:8765 ...
"%PY_EXE%" "%SCRIPT_DIR%app.py" --port 8765
endlocal
