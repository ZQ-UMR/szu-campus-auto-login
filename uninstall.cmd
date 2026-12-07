@echo off
echo This removes this user's installed helper, credentials, logs and startup link.
choice /C YN /N /M "Continue? [Y/N] "
if errorlevel 2 exit /b
call "%~dp0launch.cmd" uninstall
echo.
pause
