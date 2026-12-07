"""Verify windowed EXE and a detached child without touching campus settings."""
import json
import ctypes
from pathlib import Path
import subprocess
import sys
import tempfile
import time

with tempfile.TemporaryDirectory(prefix='szu-exe-smoke-') as directory:
    report = Path(directory) / 'report.json'
    result = subprocess.run([str(Path(sys.argv[1]).resolve()), 'self-test', str(report)], timeout=90)
    if result.returncode != 0:
        if report.exists():
            print(report.read_text('utf-8'))
        raise AssertionError('EXE failed with exit code ' + str(result.returncode))
    data = json.loads(report.read_text('utf-8'))
    assert data['ok'] and data['frozen'] and data['password_masked'] and data['dpapi']
    assert data['isolated_shortcut']
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x100000, False, data['child_pid'])
    if handle:
        try:
            assert kernel.WaitForSingleObject(handle, 60000) == 0, 'Child failed to exit'
        finally:
            kernel.CloseHandle(handle)
    child_report = report.with_suffix('.child.json')
    deadline = time.monotonic() + 60
    while not child_report.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    child = json.loads(child_report.read_text('utf-8'))
    assert child['ok'] and child['frozen'] and child['child']
    print('EXE smoke passed: Tk UI, masked input, DPAPI, isolated EXE install/shortcut, child survives parent exit.')
