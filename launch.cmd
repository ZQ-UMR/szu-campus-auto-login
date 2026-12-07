@echo off
setlocal
py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0campus_login.py" %1
  exit /b
)
python -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
if not errorlevel 1 (
  python "%~dp0campus_login.py" %1
  exit /b
)
echo Python 3.10+ was not found. Install Python from https://www.python.org/downloads/windows/
echo Enable the Python launcher or Add Python to PATH, then try again.
exit /b 1
