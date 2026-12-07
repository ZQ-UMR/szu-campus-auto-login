import importlib.util
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from urllib.parse import parse_qs, urlsplit

SOURCE = Path(__file__).resolve().parents[1] / 'campus_login.py'
spec = importlib.util.spec_from_file_location('campus', SOURCE)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class StopLoop(BaseException):
    pass


class Tests(unittest.TestCase):
    def test_campus_gzip_and_legacy_chinese_encoding(self):
        text = 'dr1003({"result":1,"NID":"校园"})'
        for raw in [text.encode('utf-8'), text.encode('gb18030'),
                    gzip.compress(text.encode('gb18030'))]:
            response = Mock()
            response.read.return_value = raw
            response.getheader.return_value = ('application/json; charset=utf-8' if raw == text.encode('utf-8')
                                                else 'text/html; charset=gb2312')
            self.assertEqual(c.response_text(response), text)

    def test_dpapi_actual_roundtrip_and_no_plaintext(self):
        secret = 'dummy-test-password-中文&+#'.encode('utf-8')
        encrypted = c.protect(secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(c.protect(encrypted, True), secret)

    def test_url_encodes_special_characters_without_changing_endpoint(self):
        password = 'a&x=2+#?中文'
        url = urlsplit(c.login_url('123@test', password, '172.29.1.2'))
        self.assertEqual(url.netloc, '172.30.255.42:801')
        self.assertEqual(parse_qs(url.query)['user_password'], [password])
        self.assertEqual(parse_qs(url.query)['user_account'], [',0,123@test'])

    def test_reply_validation(self):
        self.assertTrue(c.parse_reply('dr1003({"result":1});'))
        self.assertFalse(c.parse_reply('dr1003({"result":0,"msg":"bad"})'))
        self.assertTrue(c.parse_reply('{"result":"1"}'))
        for bad in ['<html>portal</html>', 'other({"result":1})', '{}', '[]']:
            with self.assertRaises((ValueError, json.JSONDecodeError)):
                c.parse_reply(bad)

    def test_redirect_disallowed(self):
        self.assertIsNone(c.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://evil.invalid'))

    def test_requests_disable_proxy_and_use_timeout(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.status = 200
        response.read.return_value = b'dr1003({"result":1})'
        opener = Mock()
        opener.open.return_value = response
        with patch.object(c.urllib.request, 'build_opener', return_value=opener) as build:
            self.assertTrue(c.authenticate('dummy', 'not-real', '172.29.1.2'))
            self.assertEqual(build.call_args.args[0].proxies, {})
            self.assertIsInstance(build.call_args.args[1], c.NoRedirect)
            self.assertEqual(opener.open.call_args.kwargs['timeout'], 8)

    def test_realtek_selection_excludes_virtual_ips(self):
        with patch.object(c, 'powershell', return_value='198.18.0.1\n192.168.186.1\n172.29.1.2') as ps:
            self.assertEqual(c.physical_ip(), '172.29.1.2')
            self.assertIn(c.ADAPTER, ps.call_args.args[0])
            self.assertIn('Get-NetAdapter -Physical', ps.call_args.args[0])

    def test_selected_physical_guid_is_used_and_ip_can_change(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / 'settings.json'
            guid = '12345678-abcd-1234-abcd-123456789abc'
            settings.write_text(json.dumps({'adapter_guid': guid}))
            with patch.object(c, 'SETTINGS', settings), patch.object(
                    c, 'powershell', side_effect=['172.29.1.2', '172.29.9.8']) as ps:
                self.assertEqual(c.physical_ip(), '172.29.1.2')
                self.assertEqual(c.physical_ip(), '172.29.9.8')
                self.assertIn('Get-NetAdapter -Physical', ps.call_args.args[0])
                self.assertIn(guid, ps.call_args.args[0])
                self.assertNotIn(c.ADAPTER, ps.call_args.args[0])

    def test_invalid_guid_does_not_execute_powershell(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / 'settings.json'
            settings.write_text(json.dumps({'adapter_guid': "'; bad command"}))
            with patch.object(c, 'SETTINGS', settings), patch.object(c, 'powershell') as ps:
                with self.assertRaises(ValueError):
                    c.physical_ip()
                ps.assert_not_called()

    def test_setup_auto_selects_only_physical_ethernet(self):
        item = {'Name': 'Ethernet', 'InterfaceDescription': 'Example Ethernet',
                'Guid': '12345678-abcd-1234-abcd-123456789abc'}
        with patch.object(c, 'powershell', return_value=json.dumps([item])) as ps, \
             patch('builtins.input') as ask:
            self.assertEqual(c.choose_adapter(), {'adapter_guid': item['Guid']})
            self.assertIn('Get-NetAdapter -Physical', ps.call_args.args[0])
            self.assertIn("MediaType -eq '802.3'", ps.call_args.args[0])
            ask.assert_not_called()

    def test_setup_multiple_adapters_requires_valid_selection(self):
        items = [{'Name': 'Ethernet', 'InterfaceDescription': 'Example Ethernet',
                  'Guid': '12345678-abcd-1234-abcd-123456789abc'},
                 {'Name': 'Ethernet 2', 'InterfaceDescription': 'USB Ethernet',
                  'Guid': 'abcdef12-abcd-1234-abcd-123456789abc'}]
        with patch.object(c, 'powershell', return_value=json.dumps(items)), \
             patch('builtins.input', return_value='2'):
            self.assertEqual(c.choose_adapter()['adapter_guid'], items[1]['Guid'])
        with patch.object(c, 'powershell', return_value=json.dumps(items)), \
             patch('builtins.input', return_value='0'):
            with self.assertRaises(ValueError):
                c.choose_adapter()

    def test_no_physical_ethernet_does_not_install(self):
        with patch.object(c, 'powershell', return_value=''), patch.object(c, 'install') as install:
            with self.assertRaises(RuntimeError):
                c.choose_adapter()
            install.assert_not_called()

    def loop_patches(self, directory):
        d = Path(directory)
        config = d / 'credentials.json'
        config.write_text('00')
        return patch.multiple(c, CONFIG=config, STAMP=d/'stamp', PAUSED=d/'paused',
                              SETTINGS=d/'settings.json', lock=Mock(return_value=1), init_log=Mock(),
                              protect=Mock(return_value=b'{"username":"dummy","password":"dummy"}'))

    def test_no_authentication_while_online(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            with self.loop_patches(directory), patch.object(c, 'campus_status', return_value=True), \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate') as auth, \
                 patch.object(c.time, 'sleep', side_effect=StopLoop):
                with self.assertRaises(StopLoop):
                    c.run()
                auth.assert_not_called()

    def test_three_rejections_persist_pause_and_stop(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            with self.loop_patches(directory), patch.object(c, 'campus_status', return_value=False), \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate', return_value=False) as auth, \
                 patch.object(c.time, 'sleep'), \
                 patch.object(c.time, 'time', side_effect=range(10000, 1000000, 10000)):
                c.run()
                self.assertEqual(auth.call_count, 3)
                self.assertTrue(c.PAUSED.exists())
                c.run()
                self.assertEqual(auth.call_count, 3)

    def test_public_website_access_does_not_skip_campus_login(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            with self.loop_patches(directory), patch.object(c, 'online', return_value=True) as public, \
                 patch.object(c, 'campus_status', return_value=False), \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate', side_effect=StopLoop) as auth:
                with self.assertRaises(StopLoop):
                    c.run()
                auth.assert_called_once()
                public.assert_not_called()

    def test_unknown_portal_status_backs_off_without_authentication(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.loop_patches(directory), \
                 patch.object(c, 'campus_status', side_effect=TimeoutError), \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate') as auth, \
                 patch.object(c.time, 'sleep', side_effect=StopLoop) as sleep:
                with self.assertRaises(StopLoop):
                    c.run()
                auth.assert_not_called()
                self.assertEqual(sleep.call_args.args[0], 120)

    def test_accepted_reply_breaks_sequence_of_rejections(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.loop_patches(directory), \
                 patch.object(c, 'campus_status', return_value=False), \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate', side_effect=[False, False, True, False, StopLoop]) as auth, \
                 patch.object(c.time, 'sleep'), \
                 patch.object(c.time, 'time', side_effect=range(10000, 1000000, 10000)):
                with self.assertRaises(StopLoop):
                    c.run()
                self.assertFalse(c.PAUSED.exists())
                self.assertEqual(auth.call_count, 5)

    def test_successful_login_is_verified_before_success_log(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.loop_patches(directory), \
                 patch.object(c, 'campus_status', side_effect=[False, True]) as status, \
                 patch.object(c, 'physical_ip', return_value='172.29.1.2'), \
                 patch.object(c, 'authenticate', return_value=True) as auth, \
                 patch.object(c.time, 'sleep', side_effect=[None, StopLoop]), \
                 patch.object(c.LOG, 'info') as log:
                with self.assertRaises(StopLoop):
                    c.run()
                auth.assert_called_once()
                self.assertEqual(status.call_count, 2)
                log.assert_any_call('Campus authentication restored and verified by portal.')

    def test_campus_status_validates_ip_and_status(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch.object(c.urllib.request, 'build_opener', return_value=opener):
            response.read.return_value = b'dr1003({"result":1,"v4ip":"172.29.1.2"})'
            self.assertTrue(c.campus_status('172.29.1.2'))
            with self.assertRaises(ValueError):
                c.campus_status('172.29.1.3')
            response.read.return_value = b'dr1003({"result":0})'
            self.assertFalse(c.campus_status('172.29.1.2'))
            response.read.return_value = b'dr1003({"result":9})'
            with self.assertRaises(ValueError):
                c.campus_status('172.29.1.2')


if __name__ == '__main__':
    unittest.main(verbosity=2)
