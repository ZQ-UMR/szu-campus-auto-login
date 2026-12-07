"""Windowed EXE entry point. No arguments opens setup; run starts hidden worker."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

# Windowed bootloaders do not provide console streams.
for stream in ('stdout', 'stderr'):
    if getattr(sys, stream) is None:
        setattr(sys, stream, open(os.devnull, 'w'))

import campus_login as core


def self_test(report, child=False):
    """No portal requests, real credential reads or real startup changes."""
    import tkinter as tk
    from campus_gui import SettingsWindow
    if child:
        time.sleep(3)  # Parent has exited; this instance must retain its resources.
    root = tk.Tk()
    root.withdraw()
    window = SettingsWindow(root, auto_load=False)
    root.update_idletasks()
    assert window.password_entry.cget('show') == '*'
    assert window.password.get() == '' and window.username.get() == ''
    secret = b'non-production-dpapi-smoke-test'
    assert core.protect(core.protect(secret), True) == secret
    root.destroy()
    shortcut_verified = False
    if not child:
        command = [sys.executable]
        if core.frozen():
            # Exercise the real installer and COM shortcut in a scratch profile.
            # No credentials are saved and no authentication worker is launched.
            core.APP = report.parent / 'isolated-install'
            os.environ['APPDATA'] = str(report.parent / 'isolated-roaming')
            os.environ['LOCALAPPDATA'] = str(report.parent / 'isolated-local')
            core.install()
            shortcut = json.loads(core.powershell(
                "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut(" +
                core.ps_quote(core.startup_link()) +
                "); $s | Select-Object TargetPath,Arguments | ConvertTo-Json -Compress"))
            # Windows Script Host may expand an 8.3 TEMP path to its long form.
            assert os.path.samefile(shortcut['TargetPath'], core.APP / core.EXE_NAME)
            assert shortcut['Arguments'] == 'run'
            shortcut_verified = True
            command = [str(core.APP / core.EXE_NAME)]
        else:
            command.append(str(Path(__file__).resolve()))
        command += ['smoke-child', str(report.with_suffix('.child.json'))]
        worker = subprocess.Popen(command, env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'},
                                  creationflags=subprocess.CREATE_NO_WINDOW)
    report.write_text(json.dumps({'ok': True, 'frozen': core.frozen(), 'child': child,
                                  'password_masked': True, 'dpapi': True,
                                  'isolated_shortcut': shortcut_verified,
                                  'child_pid': None if child else worker.pid}), encoding='utf-8')


def main():
    if len(sys.argv) == 2 and sys.argv[1] == 'run':
        core.run()
    elif len(sys.argv) == 3 and sys.argv[1] in ('self-test', 'smoke-child'):
        self_test(Path(sys.argv[2]), child=sys.argv[1] == 'smoke-child')
    elif len(sys.argv) == 1:
        from campus_gui import main as gui_main
        gui_main()
    else:
        raise ValueError('Unsupported desktop action')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        if len(sys.argv) == 3 and sys.argv[1] in ('self-test', 'smoke-child'):
            # Only this isolated test mode includes a traceback; it never handles
            # real credentials or portal requests. Normal UI/worker errors stay redacted.
            import traceback
            Path(sys.argv[2]).write_text(json.dumps({'ok': False, 'error': type(error).__name__,
                                                     'traceback': traceback.format_exc()}), encoding='utf-8')
        if len(sys.argv) == 1:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, '程序未能启动（' + type(error).__name__ + '）。',
                                            '校园网自动认证', 16)
        sys.exit(1)
