"""Decrypt and restore only into a newly created, disposable local PostgreSQL cluster."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import uuid

import psycopg
from psycopg import sql
from backup_tool import MAX_BYTES, decrypt_archive, fingerprints, temporary_workdir

HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def force_owned_windows_postmaster(data, executable):
    """Fallback for Windows tokens that cannot deliver pg_ctl signals."""
    import ctypes
    from ctypes import wintypes
    state = (data/'postmaster.pid').read_text(encoding='utf-8').splitlines()
    parent = int(state[0])
    if Path(state[1]).resolve() != data.resolve() or int(state[3]) == 5432:
        raise ValueError('Unexpected disposable postmaster')
    class Entry(ctypes.Structure):
        _fields_ = [('size',wintypes.DWORD),('uses',wintypes.DWORD),('pid',wintypes.DWORD),
            ('heap',ctypes.c_size_t),('module',wintypes.DWORD),('threads',wintypes.DWORD),
            ('parent',wintypes.DWORD),('priority',wintypes.LONG),('flags',wintypes.DWORD),
            ('exe',wintypes.WCHAR*260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes=[wintypes.DWORD,wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    kernel.Process32FirstW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateToolhelp32Snapshot(2,0)
    if handle==wintypes.HANDLE(-1).value:
        raise RuntimeError('Cannot inspect disposable postmaster children')
    entry=Entry();entry.size=ctypes.sizeof(entry);processes=[]
    try:
        valid=kernel.Process32FirstW(handle,ctypes.byref(entry))
        while valid:
            processes.append((entry.pid,entry.parent,entry.exe))
            valid=kernel.Process32NextW(handle,ctypes.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    owned={parent}
    while True:
        expanded=owned|{pid for pid,ancestor,_ in processes if ancestor in owned}
        if expanded==owned:break
        owned=expanded
    actual={pid for pid,_,name in processes if pid in owned and name.lower()=='postgres.exe'}
    if parent not in actual:
        raise RuntimeError('Disposable postmaster identity changed')
    ids=','.join(str(pid) for pid in [parent,*sorted(actual-{parent})])
    expected=str(executable.resolve()).replace("'","''")
    script=("$ErrorActionPreference='Stop'; $ids=@("+ids+"); foreach($id in $ids){ "
        "$p=Get-Process -Id $id -ErrorAction SilentlyContinue; "
        "if($null -ne $p -and $p.Path -eq '"+expected+"'){Stop-Process -Id $id -Force -ErrorAction SilentlyContinue}}; exit 0")
    command(['powershell.exe','-NoProfile','-NonInteractive','-Command',script], timeout=20)


def wait_postmaster(data, stop):
    """Windows postgres can re-exec: the launcher PID is not the server PID."""
    state = (data/'postmaster.pid').read_text(encoding='utf-8').splitlines()
    if Path(state[1]).resolve() != data.resolve() or int(state[3]) == 5432:
        raise ValueError('Unexpected disposable postmaster')
    if os.name != 'nt':
        stop()
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, int(state[0]))
    if not handle:
        raise RuntimeError('Cannot observe disposable postmaster exit')
    try:
        stop()
        if kernel.WaitForSingleObject(handle, 15000) != 0:
            raise RuntimeError('Disposable postmaster did not exit')
        deadline=time.monotonic()+15
        while True:
            try:
                with socket.create_connection(('127.0.0.1',int(state[3])),timeout=0.3):pass
            except (ConnectionRefusedError,TimeoutError):break
            if time.monotonic()>deadline:raise RuntimeError('Disposable port is still accepting connections')
            time.sleep(0.2)
        if (data/'postmaster.pid').exists():
            remaining=(data/'postmaster.pid').read_text(encoding='utf-8').splitlines()
            if remaining[:2]!=state[:2]:raise RuntimeError('Disposable lock identity changed')
            (data/'postmaster.pid').unlink()
    finally:
        kernel.CloseHandle(handle)


def command(args, env=None, timeout=90):
    result = subprocess.run([str(item) for item in args], env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=timeout, creationflags=HIDDEN)
    if result.returncode:
        raise RuntimeError('Disposable PostgreSQL command failed')


def restore_check(payload, private_pem, password, pg_bin):
    dump, manifest = decrypt_archive(payload, private_pem, password)
    if not 180000 <= manifest.get('server_version', 0) < 190000:
        raise ValueError('This restore check is verified for PostgreSQL 18')
    pg_bin = Path(pg_bin).resolve()
    suffix = '.exe' if os.name == 'nt' else ''
    binaries = {name: pg_bin/(name+suffix) for name in ('initdb', 'postgres', 'pg_ctl', 'pg_restore')}
    if not all(path.is_file() for path in binaries.values()):
        raise ValueError('PostgreSQL 18 tools are required')
    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1', 0))
        port = port_socket.getsockname()[1]
    if port == 5432:
        raise ValueError('Never use the ordinary application port')
    environment = {key:value for key,value in os.environ.items()
                   if key.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','LANG'}}
    process = None
    with temporary_workdir(prefix='club-restore-check-') as temporary:
        folder = Path(temporary).resolve()
        if folder.parent != Path(tempfile.gettempdir()).resolve() or not folder.name.startswith('club-restore-check-'):
            raise ValueError('Unexpected temporary workspace')
        data = folder/'pgdata'
        init_password, restore_password = secrets.token_urlsafe(40), secrets.token_urlsafe(40)
        pwfile = folder/'init-password'
        pwfile.write_text(init_password+'\n', encoding='ascii'); pwfile.chmod(0o600)
        log = (folder/'postgres.log').open('wb')
        started = time.monotonic()
        try:
            command([binaries['initdb'], '-D', data, '--username=backup_check_bootstrap',
                     '--auth-host=scram-sha-256', '--auth-local=scram-sha-256', '--pwfile='+str(pwfile),
                     '--encoding=UTF8', '--locale-provider=libc', '--locale=C',
                     '-c', 'shared_buffers=16MB', '-c', 'max_connections=12'], env=environment)
            pwfile.unlink()
            process = subprocess.Popen([str(binaries['postgres']), '-D', str(data), '-h', '127.0.0.1', '-p', str(port)],
                env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=HIDDEN)
            bootstrap = dict(host='127.0.0.1', port=port, dbname='postgres', user='backup_check_bootstrap',
                             password=init_password, connect_timeout=2)
            deadline = time.monotonic()+30
            while True:
                try:
                    admin = psycopg.connect(**bootstrap, autocommit=True)
                    break
                except psycopg.OperationalError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError('Disposable PostgreSQL did not start') from None
                    time.sleep(0.2)
            name = 'backup_restore_'+uuid.uuid4().hex
            with admin:
                admin.execute(sql.SQL('CREATE ROLE club_restore_owner LOGIN NOINHERIT NOSUPERUSER NOCREATEDB '
                    'NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}').format(sql.Literal(restore_password)))
                admin.execute(sql.SQL('CREATE DATABASE {} OWNER club_restore_owner').format(sql.Identifier(name)))
            archive_path = folder/'database.dump'
            archive_path.write_bytes(dump); archive_path.chmod(0o600)
            restore_env = {**environment, 'PGHOST':'127.0.0.1', 'PGPORT':str(port), 'PGDATABASE':name,
                'PGUSER':'club_restore_owner', 'PGPASSWORD':restore_password, 'PGCONNECT_TIMEOUT':'10'}
            # Restore has no superuser or server-program privileges, even in this disposable cluster.
            command([binaries['pg_restore'], '--no-password', '--no-owner', '--no-privileges', '--exit-on-error',
                     '--clean', '--if-exists',
                     '--single-transaction', '--dbname='+name, archive_path], env=restore_env, timeout=180)
            with psycopg.connect(host='127.0.0.1', port=port, dbname=name, user='club_restore_owner',
                                 password=restore_password, connect_timeout=5) as restored:
                actual = fingerprints(restored)
            if actual != manifest['tables']:
                raise ValueError('Restored rows or table set differ from the authenticated manifest')
            result = {'status':'restore_verified', 'tables':len(actual),
                      'rows':sum(item['rows'] for item in actual.values()),
                      'seconds':round(time.monotonic()-started,2), 'row_hashes_match':True,
                      'disposable_local_cluster':True, 'source_connection_used':False}
        finally:
            # The resolved target is checked before stopping or recursively cleaning this cluster.
            assert data.resolve().parent == folder and folder.parent == Path(tempfile.gettempdir()).resolve()
            try:
                if (data/'postmaster.pid').exists():
                    stop_env = {**environment, 'PGPASSWORD':init_password}
                    def stop():
                        try:
                            command([binaries['pg_ctl'], '-D', data, '-m', 'fast', '-w', 'stop'], env=stop_env, timeout=25)
                        except RuntimeError:
                            if os.name=='nt':
                                force_owned_windows_postmaster(data,binaries['postgres'])
                            else:
                                command([binaries['pg_ctl'], '-D', data, '-m', 'immediate', '-w', 'stop'], env=stop_env, timeout=25)
                    wait_postmaster(data, stop)
                if process is not None:
                    process.wait(timeout=10)
            finally:
                log.close()
    return {**result, 'temporary_cluster_stopped':True, 'temporary_plaintext_removed':True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup', type=Path, required=True)
    parser.add_argument('--private-key', type=Path, required=True)
    parser.add_argument('--pg-bin', type=Path,
                        default=Path(r'C:\Program Files\PostgreSQL\18\bin') if os.name=='nt' else Path('/usr/lib/postgresql/18/bin'))
    args = parser.parse_args()
    if args.backup.stat().st_size > MAX_BYTES+8192:
        raise ValueError('Oversized backup')
    password = getpass.getpass('Frase de recuperación (no se muestra): ')
    print(json.dumps(restore_check(args.backup.read_bytes(), args.private_key.read_bytes(), password, args.pg_bin)))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'status':'restore_failed', 'error':type(error).__name__}))
        raise SystemExit(1) from None
