"""Windows-only local recovery of the backup reader URL. No plaintext files or logs."""
import base64
import os
from pathlib import Path
import subprocess

from backup_tool import neon_config

HEADER = b'CLUB_AYUWN_BACKUP_READER_DPAPI_V1\n'


def cache_path():
    if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
        raise ValueError('The credential cache is for this Windows profile')
    return Path(os.environ['LOCALAPPDATA'])/'ClubAyuwn'/'backup-reader.dpapi'


def protect(payload, *, decrypt=False):
    operation = 'Unprotect' if decrypt else 'Protect'
    script = ('$ErrorActionPreference="Stop"; Add-Type -AssemblyName System.Security; '
        '$bytes=[Convert]::FromBase64String([Console]::In.ReadToEnd()); '
        f'$out=[Security.Cryptography.ProtectedData]::{operation}'
        '($bytes,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser); '
        '[Console]::Out.Write([Convert]::ToBase64String($out))')
    result = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
        input=base64.b64encode(payload), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
    if result.returncode:
        raise RuntimeError('Windows credential protection failed')
    return base64.b64decode(result.stdout, validate=True)


def save_connection(value, *, path=None):
    neon_config(value)
    path = cache_path() if path is None else Path(path)
    encrypted = HEADER+protect(value.encode('ascii'))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.dpapi.tmp')
    temporary.write_bytes(encrypted)
    temporary.replace(path)


def load_connection(*, path=None):
    path = cache_path() if path is None else Path(path)
    payload = path.read_bytes()
    if not payload.startswith(HEADER) or len(payload)>65536:
        raise ValueError('Invalid local credential cache')
    value = protect(payload[len(HEADER):], decrypt=True).decode('ascii')
    neon_config(value)
    return value


def copy_connection(value):
    neon_config(value)
    result = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
        'Set-Clipboard -Value ([Console]::In.ReadToEnd())'], input=value.encode('ascii'),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
    if result.returncode:
        raise RuntimeError('Could not copy the backup reader connection')
