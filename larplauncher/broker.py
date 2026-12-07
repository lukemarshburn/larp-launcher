# Larp Launcher - GNU GPL v3; see LICENSE.
# The broker launch and pipe protocol follow Save Garage's engine/xbox_cloud/native_bridge.py by LotteWS (GPL-3.0),
# and windows/*.ps1 are LotteWS's scripts from Save Garage, unchanged.
"""Signs Xbox Live requests with the Xbox app's own sign-in.

windows/launch_xbox_app_broker.ps1 starts windows/native_storage_broker.ps1 inside the Xbox app's package
(Invoke-CommandInDesktopPackage). There the Xbox app's sign-in library signs each request. The broker answers on a
named pipe only this Windows user can open, and only for the account's Title Hub history and the game's own Connected
Storage. No password, token or cookie reaches this process or the disk."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
SCRIPTS = Path(__file__).resolve().parent / 'windows'
ZERO_SCID = '00000000-0000-0000-0000-000000000000'


class BrokerError(RuntimeError):
    pass


def powershell():
    root = Path(os.environ.get('SystemRoot') or r'C:\Windows')
    tail = Path('WindowsPowerShell') / 'v1.0' / 'powershell.exe'
    exe = root / 'System32' / tail
    if sys.maxsize <= 2 ** 32 and (root / 'Sysnative' / tail).is_file():
        exe = root / 'Sysnative' / tail
    if not exe.is_file():
        raise BrokerError('Windows PowerShell was not found. This program needs Windows 10 or 11.')
    return str(exe)


KNOWN = {
    'No Xbox app account is signed in': 'Sign in to the Xbox app on this PC with the account you play the game on.',
    'Selected Xbox app account mismatch': 'The Xbox app is signed in to a different account than before.',
    'Native authentication timed out': 'The Xbox app sign-in did not answer. Open the Xbox app, check you are signed in, and try again.',
}


class NativeBroker:
    """One broker process. scid=None signs in for Title Hub only (to find the game); the game's SCID and XUID open its
    Connected Storage."""

    def __init__(self, scid=None, xuid=''):
        if os.name != 'nt':
            raise BrokerError('Xbox cloud access needs Windows with the Xbox app installed.')
        self.stream = None
        self.state = {}
        self.job = Path(tempfile.mkdtemp(prefix='larplauncher-broker-'))
        try:
            target = {'scid': scid or ZERO_SCID, 'xuid': xuid or ''}
            metadata, ready = self.job / 'target.json', self.job / 'state.json'
            metadata.write_text(json.dumps(target), encoding='utf-8')
            self.pipe_name = 'XboxSaveTransfer-' + uuid.uuid4().hex
            for p in (metadata, ready):
                if any(c in str(p) for c in '"\r\n\x00'):
                    raise BrokerError('The temp folder path holds a character the Xbox broker cannot use.')
            command = [powershell(), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
                       str(SCRIPTS / 'launch_xbox_app_broker.ps1'), '-Metadata', str(metadata), '-Output', str(ready),
                       '-PipeName', self.pipe_name]
            try:
                launched = subprocess.run(command, capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
            except subprocess.TimeoutExpired:
                raise BrokerError('The Xbox app broker did not start within 30 s.') from None
            if launched.returncode:
                raise BrokerError('Could not start inside the Xbox app (exit %d). Install the Xbox app from the '
                                  'Microsoft Store, sign in, and make sure Gaming Services is installed.'
                                  % launched.returncode)
            self._connect(ready, xuid)
        except BaseException:
            self.close()
            raise

    def _connect(self, ready, xuid):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                state = json.loads(ready.read_text(encoding='utf-8-sig'))
            except (FileNotFoundError, PermissionError, ValueError):
                time.sleep(0.1)
                continue
            if state.get('errorType'):
                reason = state.get('reason')
                raise BrokerError(KNOWN.get(reason) or 'The Xbox app sign-in failed (%s, %s%s).' % (
                    state.get('errorType'), state.get('hresult'), ', ' + reason if reason else ''))
            if state.get('ready'):
                raw = open('\\\\.\\pipe\\' + self.pipe_name, 'r+b', buffering=0)
                self.stream = io.BufferedRWPair(raw, raw, 65536)
                got = str(state.get('xuid', ''))
                if not state.get('server_profile_verified') or not re.fullmatch(r'\d{1,20}', got) or (xuid and got != xuid):
                    raise BrokerError('The Xbox account changed during sign-in; try again.')
                self.state = state
                return
            time.sleep(0.1)
        raise BrokerError('The Xbox app sign-in did not finish within a minute.')

    @property
    def xuid(self):
        return str(self.state['xuid'])

    @property
    def gamertag(self):
        return self.state.get('gamertag') or ''

    def exchange(self, payload):
        if self.stream is None:
            raise BrokerError('The Xbox broker connection is closed.')
        self.stream.write(json.dumps(payload, ensure_ascii=True, separators=(',', ':')).encode() + b'\n')
        self.stream.flush()
        line = self.stream.readline()
        if not line:
            raise BrokerError('The Xbox broker disconnected.')
        result = json.loads(line)
        if result.get('native_error'):
            raise BrokerError('Xbox request failed: %s / %s / %s' % (result.get('hresult'), result.get('stage'),
                                                                    result.get('diagnostic', '')))
        return result

    def close(self):
        if self.stream is not None:
            try:
                self.exchange({'command': 'close'})
            except (OSError, ValueError, BrokerError):
                pass
            try:
                self.stream.close()
            except OSError:
                pass
            self.stream = None
        shutil.rmtree(getattr(self, 'job', ''), ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
