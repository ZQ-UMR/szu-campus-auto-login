"""SZU dormitory authentication helper. Python 3.10+, Windows only."""
import argparse
import ctypes
from ctypes import wintypes
import getpass
import gzip
import http.client
import io
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

APP = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SZUCampusAutoLogin'
CONFIG = APP / 'credentials.json'
SETTINGS = APP / 'settings.json'
PAUSED = APP / 'authentication-paused'
STAMP = APP / 'last-attempt'
PORTAL = 'http://172.30.255.42:801/eportal/portal/login'
ADAPTER = 'Realtek PCIe GbE Family Controller'
PROBES = ('www.baidu.com', 'cn.bing.com')
LOG = logging.getLogger('campus')
EXE_NAME = 'SZUCampusAutoLogin.exe'


def frozen():
    return bool(getattr(sys, 'frozen', False))


def worker_command():
    if frozen():
        return [str(APP / EXE_NAME), 'run']
    return [str(Path(sys.executable).with_name('pythonw.exe')),
            str(APP / 'campus_login.py'), 'run']


def start_worker():
    environment = dict(os.environ)
    if frozen():
        # The new onefile process must keep its own resources after the GUI exits.
        environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    subprocess.Popen(worker_command(), env=environment,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    """Current-user DPAPI; no machine-wide flag and no UI."""
    raw = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.cast(raw, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        fn = api.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing))
    else:
        fn = api.CryptProtectData
        fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(incoming), 'SZU campus credentials', None, None, None,
                1, ctypes.byref(outgoing))
    fn.restype = wintypes.BOOL
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        kernel.LocalFree(outgoing.data)


def atomic_write(path, text):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


def powershell(script):
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                             '-Command', script], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=20,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError('Windows configuration command failed')
    return result.stdout.strip()


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def physical_ip():
    selector = "$_.InterfaceDescription -eq " + ps_quote(ADAPTER)
    if SETTINGS.exists():
        settings = json.loads(SETTINGS.read_text('utf-8'))
        guid = settings['adapter_guid']
        if not isinstance(guid, str) or not re.fullmatch(r'\{?[0-9a-fA-F-]{36}\}?', guid):
            raise ValueError('Invalid adapter selection')
        selector = "[string]$_.InterfaceGuid -eq " + ps_quote(guid)
    command = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
               "Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' -and "
               + selector + " } | "
               "ForEach-Object { Get-NetIPAddress -InterfaceIndex $_.ifIndex "
               "-AddressFamily IPv4 -ErrorAction SilentlyContinue } | "
               "Select-Object -ExpandProperty IPAddress")
    for value in powershell(command).splitlines():
        try:
            addr = ipaddress.IPv4Address(value.strip())
            if addr in ipaddress.IPv4Network('172.16.0.0/12'):
                return str(addr)
        except ValueError:
            pass
    return None


def list_adapters():
    command = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
               "@(Get-NetAdapter -Physical | Where-Object { $_.MediaType -eq '802.3' } | "
               "Select-Object Name,InterfaceDescription,@{n='Guid';e={[string]$_.InterfaceGuid}}) | "
               "ConvertTo-Json -Compress")
    value = powershell(command)
    adapters = json.loads(value) if value else []
    if isinstance(adapters, dict):
        adapters = [adapters]
    return adapters


def choose_adapter():
    """Persist a physical Ethernet GUID, never a default route or a current IP."""
    adapters = list_adapters()
    if not adapters:
        raise RuntimeError('No physical Ethernet adapter found. Connect the campus cable first.')
    print('Physical Ethernet adapters (virtual adapters are excluded):')
    for index, adapter in enumerate(adapters, 1):
        print(f"{index}. {adapter['Name']} / {adapter['InterfaceDescription']}")
    if len(adapters) == 1:
        chosen = adapters[0]
    else:
        choice = input('Select the campus Ethernet adapter number: ').strip()
        if not choice.isdigit() or not 1 <= int(choice) <= len(adapters):
            raise ValueError('Invalid adapter number')
        chosen = adapters[int(choice) - 1]
    guid = chosen['Guid']
    if not re.fullmatch(r'\{?[0-9a-fA-F-]{36}\}?', guid):
        raise ValueError('Invalid adapter GUID')
    return {'adapter_guid': guid}


def online():
    # Direct TLS connections: neither HTTP proxy variables nor Windows web proxies.
    # Verify certificates/host names; do not follow redirects to captive portals.
    for host in PROBES:
        conn = http.client.HTTPSConnection(host, timeout=6)
        try:
            conn.request('GET', '/robots.txt', headers={'User-Agent': 'SZUCampusHelper/1.0'})
            response = conn.getresponse()
            body = response.read(16384).lower()
            if response.status == 200 and b'user-agent:' in body:
                return True
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
    return False


def login_url(username, password, ip):
    params = {'callback': 'dr1003', 'login_method': '1',
              'user_account': ',0,' + username, 'user_password': password,
              'wlan_user_ip': ip, 'wlan_user_ipv6': '',
              'wlan_user_mac': '000000000000', 'wlan_ac_ip': '', 'wlan_ac_name': '',
              'jsVersion': '4.1.3', 'terminal_type': '1', 'lang': 'zh-cn', 'v': '6275'}
    return PORTAL + '?' + urllib.parse.urlencode(params)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_reply(text):
    return str(parse_payload(text)['result']) == '1'


def parse_payload(text):
    text = text.strip()
    match = re.fullmatch(r'dr1003\s*\((.*)\)\s*;?', text, re.S)
    payload = json.loads(match.group(1) if match else text)
    if not isinstance(payload, dict) or 'result' not in payload:
        raise ValueError('Unexpected portal reply')
    return payload


def response_text(response):
    raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Portal response too large')
    # The campus server sometimes returns gzip or legacy GBK without useful headers.
    if raw[:2] == b'\x1f\x8b':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError('Portal response too large')
    content_type = response.getheader('Content-Type', '')
    if isinstance(content_type, str) and re.search(
            r'charset\s*=\s*["\x27]?(?:gb2312|gbk|gb18030)', content_type, re.I):
        return raw.decode('gb18030')
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('gb18030')


def campus_status(expected_ip=None):
    """Use the same read-only status API as the campus portal, not public sites."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    query = urllib.parse.urlencode({'callback': 'dr1003', '_': str(int(time.time() * 1000))})
    req = urllib.request.Request('http://172.30.255.42/drcom/chkstatus?' + query,
                                 headers={'Cache-Control': 'no-cache'})
    with opener.open(req, timeout=8) as response:
        data = parse_payload(response_text(response))
    value = str(data['result'])
    if value not in ('0', '1'):
        raise ValueError('Unexpected campus status')
    # Avoid treating another adapter/session as the physical wired connection.
    reported_ip = str(data.get('v4ip', '')).strip()
    if expected_ip and reported_ip not in ('', '0.0.0.0', expected_ip):
        raise ValueError('Campus status belongs to a different network address')
    return value == '1'


def authenticate(username, password, ip):
    # Never route passwords through an environment-configured proxy or a redirect.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(login_url(username, password, ip), headers={
        'User-Agent': 'Mozilla/5.0', 'Referer': 'http://172.30.255.42/'})
    with opener.open(req, timeout=8) as response:
        if response.status != 200:
            raise ValueError('Unexpected portal status')
        return parse_reply(response_text(response))


def lock():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel.CreateMutexW(None, False, 'Local\\SZUCampusAutoLogin-v1')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        return None
    return handle


def init_log():
    handler = RotatingFileHandler(APP / 'campus.log', maxBytes=262144,
                                  backupCount=2, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)


def run():
    if not CONFIG.exists():
        return
    mutex = lock()
    if mutex is None:
        return
    init_log()
    try:
        creds = json.loads(protect(bytes.fromhex(CONFIG.read_text('utf-8')), True))
    except Exception:
        LOG.error('Cannot decrypt credentials. Run setup again as the same Windows user.')
        return
    failures, delay, previous = 0, 60, None
    ip, ip_checked = None, 0
    LOG.info('Worker v2 started; campus authentication status checked every 15 seconds.')
    while True:
        try:
            if PAUSED.exists():
                return
            if not ip or time.monotonic() - ip_checked >= 60:
                ip = physical_ip()
                ip_checked = time.monotonic()
            if not ip:
                if previous != 'no-adapter':
                    LOG.info('Waiting for physical wired campus IPv4 address.')
                previous = 'no-adapter'
                time.sleep(15)
                continue
            if campus_status(ip):
                if previous != 'authenticated':
                    LOG.info('Campus portal confirms authenticated wired session.')
                previous, failures, delay = 'authenticated', 0, 60
                time.sleep(15)
                continue
            if previous != 'unauthenticated':
                LOG.info('Campus portal reports not authenticated; preparing login.')
            previous = 'unauthenticated'
            try:
                elapsed = time.time() - float(STAMP.read_text('utf-8'))
            except (OSError, ValueError):
                elapsed = 999999
            if elapsed < delay:
                time.sleep(min(30, max(1, delay - elapsed)))
                continue
            atomic_write(STAMP, str(time.time()))
            accepted = authenticate(creds['username'], creds['password'], ip)
            # Give the gateway time to apply authentication before verifying.
            time.sleep(8)
            if campus_status(ip):
                LOG.info('Campus authentication restored and verified by portal.')
                failures, delay, previous = 0, 60, 'online'
            elif accepted:
                LOG.warning('Login accepted, but portal status not authenticated yet; waiting.')
                failures = 0
                delay = 900
            else:
                failures += 1
                LOG.warning('Portal rejected authentication (%s/3). No response or URL logged.', failures)
                delay = min(900, delay * 2)
                if failures >= 3:
                    atomic_write(PAUSED, 'Authentication rejected three times. Run setup again.\n')
                    LOG.error('Authentication paused. Check credentials/portal with local setup.')
                    return
        except Exception as error:
            # Exception messages from HTTP libraries can include the credential URL.
            LOG.warning('Temporary failure (%s); retry backed off.', type(error).__name__)
            delay = min(900, delay * 2)
            ip = None
            time.sleep(delay)
            continue
        time.sleep(15)


def startup_link():
    return Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Startup/SZU Campus Auto Login.lnk'


def install():
    APP.mkdir(parents=True, exist_ok=True)
    # Restrict local files to this user and SYSTEM. DPAPI also binds stored secrets.
    sid = powershell('[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value')
    subprocess.run(['icacls.exe', str(APP), '/inheritance:r', '/grant:r',
                    '*' + sid + ':(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'],
                   check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if not frozen() and not Path(sys.executable).with_name('pythonw.exe').exists():
        raise RuntimeError('pythonw.exe is missing')
    stop_worker()
    if frozen():
        target = APP / EXE_NAME
        if Path(sys.executable).resolve() != target.resolve():
            shutil.copy2(sys.executable, target)
    else:
        target = APP / 'campus_login.py'
        if Path(__file__).resolve() != target.resolve():
            shutil.copy2(__file__, target)
    link = startup_link()
    link.parent.mkdir(parents=True, exist_ok=True)
    command = worker_command()
    args = subprocess.list2cmdline(command[1:])
    powershell('$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut(' +
               ps_quote(link) + '); $s.TargetPath=' + ps_quote(command[0]) +
               '; $s.Arguments=' + ps_quote(args) + '; $s.WorkingDirectory=' +
               ps_quote(APP) + '; $s.WindowStyle=7; $s.Save()')
    print('Installed for the current Windows user. No credentials means no login attempts.')


def configure():
    print('SZU dormitory network helper / Local setup')
    print('Credentials are encrypted with Windows DPAPI for this Windows user.')
    print('The campus endpoint uses unencrypted HTTP; that transport limitation remains.')
    print('Uses your own valid campus account. Does not change power or Windows sign-in settings.')
    username = input('Campus username: ').strip()
    password = getpass.getpass('Campus password (hidden): ')
    if not username or not password or any(c in username for c in '\r\n'):
        raise ValueError('Username and password must be non-empty')
    settings = choose_adapter()
    save_configuration(username, password, settings)
    print('Saved and started in background. Run status.cmd to inspect results.')


def save_configuration(username, password, settings):
    if not username.strip() or not password or any(c in username for c in '\r\n'):
        raise ValueError('Invalid credentials')
    guid = settings.get('adapter_guid', '')
    if not isinstance(guid, str) or not re.fullmatch(r'\{?[0-9a-fA-F-]{36}\}?', guid):
        raise ValueError('Invalid adapter selection')
    encrypted = protect(json.dumps({'username': username, 'password': password},
                                  ensure_ascii=False).encode('utf-8'))
    install()
    atomic_write(CONFIG, encrypted.hex())
    atomic_write(SETTINGS, json.dumps(settings))
    PAUSED.unlink(missing_ok=True)
    STAMP.unlink(missing_ok=True)
    start_worker()


def worker_pids():
    # Match exact installed paths and run argument, including onefile parent/child.
    target = str(APP / 'campus_login.py')
    expr = ("Get-CimInstance Win32_Process | Where-Object { "
            "(($_.Name -in @('python.exe','pythonw.exe') -and "
            "$_.CommandLine -and $_.CommandLine.Contains(" + ps_quote(target) + ")) -or "
            "$_.ExecutablePath -eq " + ps_quote(APP / EXE_NAME) + ") -and "
            "$_.CommandLine -match '\\brun\\s*$' } | Select-Object -ExpandProperty ProcessId")
    return [int(x) for x in powershell(expr).splitlines() if x.strip().isdigit()]


def stop_worker():
    for pid in worker_pids():
        subprocess.run(['taskkill.exe', '/PID', str(pid), '/T', '/F'],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def uninstall():
    startup_link().unlink(missing_ok=True)
    stop_worker()
    # Exact known files only. Preserve unknown files and never recursively delete a path.
    for name in ('credentials.json', 'credentials.json.tmp', 'settings.json', 'settings.json.tmp', 'authentication-paused',
                 'last-attempt', 'last-attempt.tmp', 'campus.log', 'campus.log.1',
                 'campus.log.2', 'campus_login.py'):
        (APP / name).unlink(missing_ok=True)
    # Windows locks an executable while its settings window is open. Credentials
    # and startup are already removed; allow the user to delete the inert EXE later.
    try:
        (APP / EXE_NAME).unlink(missing_ok=True)
    except PermissionError:
        print('Close this window before deleting the remaining installed EXE.')
    print('Removed startup entry, worker, encrypted credentials and logs.')


def status():
    print('Credentials configured:', CONFIG.exists())
    print('Startup installed:', startup_link().exists())
    print('Authentication paused:', PAUSED.exists())
    print('Background worker running:', bool(worker_pids()))
    try:
        ip = physical_ip()
        print('Campus portal authenticated:', campus_status(ip) if ip else 'No wired campus IPv4')
    except Exception as error:
        print('Campus portal status unavailable:', type(error).__name__)
    print('Current direct Internet check:', online())
    log = APP / 'campus.log'
    if log.exists():
        print('\nRecent log (contains no credentials):')
        print('\n'.join(log.read_text('utf-8').splitlines()[-20:]))


def diagnose():
    print('Credentials configured:', CONFIG.exists())
    print('Physical wired campus IPv4 present:', physical_ip() is not None)
    print('Direct Internet check:', online())
    print('This check does not submit credentials or change settings.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install', 'configure', 'run', 'status', 'diagnose', 'uninstall'])
    action = parser.parse_args().action
    globals()[action]()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        # Avoid exposing credential-bearing HTTP exception strings in any mode.
        if len(sys.argv) > 1 and sys.argv[1] != 'run':
            print('Operation failed:', type(error).__name__)
            if isinstance(error, RuntimeError):
                print('Check Python/pythonw, the physical Ethernet adapter and Windows permissions.')
        sys.exit(1)
