"""Bundle the application and the licenses of its embedded runtime."""
import importlib.metadata
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk

root = Path(__file__).resolve().parents[1]
os.chdir(root)
dist = root / 'dist'
dist.mkdir(exist_ok=True)
window = tk.Tk()
window.withdraw()
tcl = Path(window.tk.eval('info library')) / 'license.terms'
tk_license = Path(window.tk.eval('set tk_library')) / 'license.terms'
window.destroy()
distribution = importlib.metadata.distribution('pyinstaller')
pyinstaller_license = next(distribution.locate_file(f) for f in distribution.files
                          if str(f).endswith('/licenses/COPYING.txt'))
licenses = [('Project MIT license', root/'LICENSE'),
            ('Python runtime and included third-party notices', Path(sys.base_prefix)/'LICENSE.txt'),
            ('Tcl/Tk runtime', tk_license), ('PyInstaller bootloader and exception', pyinstaller_license)]
if tcl.exists():
    licenses.append(('Tcl runtime', tcl))
notice = dist/'THIRD_PARTY_LICENSES.txt'
notice.write_text('\n\n'.join(title + '\n' + '='*60 + '\n' + path.read_text('utf-8', errors='replace')
                              for title, path in licenses), encoding='utf-8')
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
                '--onefile', '--windowed', '--noupx', '--name', 'SZUCampusAutoLogin',
                '--add-data', str(notice) + os.pathsep + 'licenses', 'desktop.py'], check=True)
