$ErrorActionPreference = 'Stop'
python tools/build_exe.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
python tools/smoke_exe.py dist/SZUCampusAutoLogin.exe
if ($LASTEXITCODE -ne 0) { throw 'EXE smoke failed' }
