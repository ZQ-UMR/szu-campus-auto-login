"""Installer tests only use temporary files and mocked Windows process commands."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import campus_login as c


class DesktopTests(unittest.TestCase):
    def test_frozen_command_needs_no_python(self):
        with patch.object(c.sys, 'frozen', True, create=True):
            self.assertEqual(c.worker_command(), [str(c.APP / c.EXE_NAME), 'run'])

    def test_source_command_still_uses_pythonw(self):
        with patch.object(c.sys, 'frozen', False, create=True):
            command = c.worker_command()
            self.assertEqual(Path(command[0]).name, 'pythonw.exe')
            self.assertEqual(command[1:], [str(c.APP / 'campus_login.py'), 'run'])

    def test_frozen_worker_has_independent_pyinstaller_environment(self):
        with patch.object(c.sys, 'frozen', True, create=True), \
             patch.object(c.subprocess, 'Popen') as spawn:
            c.start_worker()
            self.assertEqual(spawn.call_args.args[0], [str(c.APP / c.EXE_NAME), 'run'])
            self.assertEqual(spawn.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'], '1')
            self.assertTrue(spawn.call_args.kwargs['creationflags'] & c.subprocess.CREATE_NO_WINDOW)

    def test_exe_configuration_encrypts_and_installs_in_temporary_location(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = base / 'installed'
            source = base / 'download.exe'
            source.write_bytes(b'test executable placeholder')
            paths = dict(APP=app, CONFIG=app/'credentials.json', SETTINGS=app/'settings.json',
                         PAUSED=app/'authentication-paused', STAMP=app/'last-attempt')
            settings = {'adapter_guid': '12345678-abcd-1234-abcd-123456789abc'}
            with patch.multiple(c, **paths), \
                 patch.object(c.sys, 'frozen', True, create=True), \
                 patch.object(c.sys, 'executable', str(source)), \
                 patch.dict(os.environ, {'APPDATA': str(base/'roaming')}), \
                 patch.object(c, 'powershell', return_value='S-1-5-21-test') as ps, \
                 patch.object(c.subprocess, 'run'), \
                 patch.object(c, 'stop_worker') as stop, \
                 patch.object(c, 'start_worker') as start:
                c.save_configuration('dummy-account', 'dummy-password', settings)
                stop.assert_called_once()
                start.assert_called_once()
                self.assertEqual((app/c.EXE_NAME).read_bytes(), source.read_bytes())
                encrypted = c.CONFIG.read_text('utf-8')
                self.assertNotIn('dummy-password', encrypted)
                restored = json.loads(c.protect(bytes.fromhex(encrypted), True))
                self.assertEqual(restored['password'], 'dummy-password')
                self.assertEqual(json.loads(c.SETTINGS.read_text()), settings)
                shortcut = ps.call_args.args[0]
                self.assertIn(c.EXE_NAME, shortcut)
                self.assertNotIn('pythonw.exe', shortcut)
                self.assertIn("$s.Arguments='run'", shortcut)

    def test_invalid_setup_does_not_stop_or_install(self):
        with patch.object(c, 'install') as install:
            for account, password, settings in [('', 'dummy', {}), ('dummy', '', {}),
                                                  ('dummy', 'dummy', {'adapter_guid': 'invalid'})]:
                with self.assertRaises(ValueError):
                    c.save_configuration(account, password, settings)
            install.assert_not_called()

    def test_worker_detection_matches_installed_exe_and_legacy_script(self):
        with patch.object(c, 'powershell', return_value='123\n456') as ps:
            self.assertEqual(c.worker_pids(), [123, 456])
            command = ps.call_args.args[0]
            self.assertIn(str(c.APP/c.EXE_NAME), command)
            self.assertIn(str(c.APP/'campus_login.py'), command)
            self.assertIn('ExecutablePath -eq', command)
            self.assertIn('run', command)


if __name__ == '__main__':
    unittest.main()
