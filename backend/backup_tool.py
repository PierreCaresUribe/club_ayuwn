"""Portable database backups. No Django initialization, .env loading or payment API."""
import argparse
from contextlib import contextmanager
import getpass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlsplit
import uuid
import zipfile

import certifi
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import psycopg
from psycopg import sql

MAGIC = b'CLUB_AYUWN_BACKUP_V1\n'
MAX_BYTES = 32 * 1024 * 1024
ROLE = 'club_ayuwn_backup'
REPO = Path(__file__).resolve().parent.parent


@contextmanager
def temporary_workdir(prefix='club-backup-'):
    if not re.fullmatch(r'club-[a-z-]+', prefix):
        raise ValueError('Unexpected temporary-directory prefix')
    root = Path(tempfile.gettempdir()).resolve()
    expected_name = prefix+uuid.uuid4().hex
    folder = root/expected_name
    # Inherit the user's temporary-folder ACL on Windows; use owner-only mode on Unix.
    folder.mkdir(mode=0o777 if os.name == 'nt' else 0o700)
    try:
        yield folder
    finally:
        if folder.exists():
            if folder.resolve().parent != root or folder.name != expected_name or folder.is_symlink():
                raise ValueError('Unexpected cleanup target')
            if (folder/'pgdata/postmaster.pid').exists():
                raise RuntimeError('A running disposable cluster must be stopped before cleanup')
            for attempt in range(10):
                try:
                    shutil.rmtree(folder)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.5)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def key_id(public):
    return hashlib.sha256(public.public_bytes(serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()


def public_key(pem):
    key = serialization.load_pem_public_key(pem)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 4096:
        raise ValueError('Expected RSA-4096 public key')
    return key


def generate_keys(directory, password):
    directory = Path(directory).resolve()
    if directory.is_relative_to(REPO) or len(password) < 15:
        raise ValueError('Keep recovery keys outside the repository; use a long passphrase')
    directory.mkdir(parents=True, exist_ok=True)
    private_path, public_path = directory/'recuperacion.pem', directory/'publica.pem'
    if private_path.exists() or public_path.exists():
        raise FileExistsError('Existing recovery keys must not be overwritten')
    private = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    with private_path.open('xb') as stream:
        stream.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode('utf-8'))))
    private_path.chmod(0o600)
    with public_path.open('xb') as stream:
        stream.write(private.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo))
    return key_id(private.public_key())


def encrypt_archive(dump, manifest, pem):
    public = public_key(pem)
    if not dump.startswith(b'PGDMP') or len(dump) > MAX_BYTES:
        raise ValueError('Invalid or oversized PostgreSQL archive')
    manifest = {**manifest, 'dump_sha256': hashlib.sha256(dump).hexdigest()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr('database.dump', dump)
        archive.writestr('manifest.json', canonical(manifest))
    if buffer.tell() > MAX_BYTES:
        raise ValueError('Backup exceeds MVP storage bound')
    symmetric, nonce = AESGCM.generate_key(bit_length=256), secrets.token_bytes(12)
    wrapped = public.encrypt(symmetric, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
        algorithm=hashes.SHA256(), label=b'club-ayuwn-backup-v1'))
    header = canonical({'version': 1, 'algorithm': 'RSA-OAEP-SHA256+AES-256-GCM',
        'key_id': key_id(public), 'wrapped_key': wrapped.hex(), 'nonce': nonce.hex()})
    return MAGIC + struct.pack('!I', len(header)) + header + AESGCM(symmetric).encrypt(nonce, buffer.getvalue(), header)


def decrypt_archive(payload, private_pem, password):
    if len(payload) > MAX_BYTES + 8192 or not payload.startswith(MAGIC):
        raise ValueError('Invalid backup envelope')
    offset = len(MAGIC)
    size = struct.unpack('!I', payload[offset:offset+4])[0]
    if not 0 < size <= 4096:
        raise ValueError('Invalid backup header')
    raw = payload[offset+4:offset+4+size]
    header = json.loads(raw)
    if (canonical(header) != raw or set(header) != {'version', 'algorithm', 'key_id', 'wrapped_key', 'nonce'}
            or header['version'] != 1 or header['algorithm'] != 'RSA-OAEP-SHA256+AES-256-GCM'):
        raise ValueError('Unsupported backup format')
    private = serialization.load_pem_private_key(private_pem, password=password.encode('utf-8'))
    if not isinstance(private, rsa.RSAPrivateKey) or private.key_size != 4096 or key_id(private.public_key()) != header['key_id']:
        raise ValueError('Wrong recovery key')
    nonce, wrapped = bytes.fromhex(header['nonce']), bytes.fromhex(header['wrapped_key'])
    if len(nonce) != 12 or len(wrapped) != 512:
        raise ValueError('Invalid encryption parameters')
    symmetric = private.decrypt(wrapped, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
        algorithm=hashes.SHA256(), label=b'club-ayuwn-backup-v1'))
    plaintext = AESGCM(symmetric).decrypt(nonce, payload[offset+4+size:], raw)
    with zipfile.ZipFile(io.BytesIO(plaintext)) as archive:
        entries = archive.infolist()
        if (len(entries) != 2 or {item.filename for item in entries} != {'database.dump', 'manifest.json'}
                or any(item.compress_type != zipfile.ZIP_STORED for item in entries)
                or sum(item.file_size for item in entries) > MAX_BYTES):
            raise ValueError('Invalid backup contents')
        dump, manifest = archive.read('database.dump'), json.loads(archive.read('manifest.json'))
    if (not dump.startswith(b'PGDMP') or manifest.get('format') != 1 or manifest.get('schema') != 'public'
            or manifest.get('dump_sha256') != hashlib.sha256(dump).hexdigest()
            or not isinstance(manifest.get('tables'), dict) or not manifest['tables']):
        raise ValueError('Invalid backup manifest')
    for table, summary in manifest['tables'].items():
        if (not re.fullmatch(r'public\.[a-z][a-z0-9_]*', table) or not isinstance(summary, dict)
                or type(summary.get('rows')) is not int or summary['rows'] < 0
                or not re.fullmatch(r'[0-9a-f]{64}', summary.get('sha256', ''))):
            raise ValueError('Invalid table verification data')
    return dump, manifest


def neon_config(value, *, role=ROLE):
    try:
        parts = urlsplit(value)
        query = parse_qs(parts.query, strict_parsing=True)
        if (parts.scheme not in {'postgres', 'postgresql'} or not parts.hostname
                or not re.fullmatch(r'[a-z0-9.-]+\.neon\.tech', parts.hostname)
                or '-pooler.' in parts.hostname or parts.port not in (None, 5432)
                or unquote(parts.username or '') != role or not parts.password or parts.fragment
                or unquote(parts.path) != '/neondb'
                or set(query) - {'sslmode', 'channel_binding'}
                or any(len(values) != 1 for values in query.values())
                or query.get('sslmode', ['verify-full'])[0] not in {'verify-full', 'require'}
                or query.get('channel_binding', ['require'])[0] != 'require'):
            raise ValueError
        return {'host': parts.hostname, 'port': 5432, 'dbname': 'neondb', 'user': role,
                'password': unquote(parts.password), 'sslmode': 'verify-full',
                'sslrootcert': certifi.where(), 'channel_binding': 'require', 'connect_timeout': 10}
    except (ValueError, TypeError):
        raise ValueError('Invalid direct Neon backup connection') from None


def provision_reader(connection, password):
    """Create a new reader only. Existing roles and passwords are never replaced."""
    if connection.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', [ROLE]).fetchone():
        raise ValueError('Backup role already exists; do not rotate it implicitly')
    connection.execute(sql.SQL('CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE '
        'NOREPLICATION NOBYPASSRLS PASSWORD {}').format(sql.Identifier(ROLE), sql.Literal(password)))
    name, owner = connection.execute('SELECT current_database(), current_user').fetchone()
    role = sql.Identifier(ROLE)
    connection.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(name), role))
    connection.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(role))
    connection.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}').format(role))
    connection.execute(sql.SQL('GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO {}').format(role))
    connection.execute(sql.SQL('ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT ON TABLES TO {}')
        .format(sql.Identifier(owner), role))
    connection.execute(sql.SQL('ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT ON SEQUENCES TO {}')
        .format(sql.Identifier(owner), role))


def recover_reader_password(connection, password):
    """Explicit recovery of this reader only; preserve every role privilege."""
    row = connection.execute('SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls '
        'FROM pg_roles WHERE rolname=%s', [ROLE]).fetchone()
    if row is None:
        provision_reader(connection, password)
        return
    if not row[0] or any(row[1:]) or connection.execute(
        'SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=%s))', [ROLE]).fetchone()[0]:
        raise ValueError('Refusing to modify an unexpected elevated role')
    connection.execute(sql.SQL('ALTER ROLE {} PASSWORD {}').format(sql.Identifier(ROLE), sql.Literal(password)))


def pg_environment(config):
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'HOME', 'LANG'}}
    mapping = {'host': 'PGHOST', 'port': 'PGPORT', 'dbname': 'PGDATABASE', 'user': 'PGUSER',
               'password': 'PGPASSWORD', 'sslmode': 'PGSSLMODE', 'sslrootcert': 'PGSSLROOTCERT',
               'channel_binding': 'PGCHANNELBINDING'}
    environment.update({target: str(config[source]) for source, target in mapping.items() if source in config})
    environment.update(PGCONNECT_TIMEOUT='10', PGCLIENTENCODING='UTF8',
        PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=120000')
    return environment


def verify_reader(connection):
    role = connection.execute('''SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
        FROM pg_roles WHERE rolname=current_user''').fetchone()
    if not role or not role[0] or any(role[1:]):
        raise ValueError('Backup role must be non-administrative')
    if connection.execute('''SELECT
        EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)) OR
        EXISTS(SELECT 1 FROM pg_database WHERE datdba=(SELECT oid FROM pg_roles WHERE rolname=current_user)) OR
        EXISTS(SELECT 1 FROM pg_namespace WHERE nspowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)) OR
        EXISTS(SELECT 1 FROM pg_class WHERE relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)) OR
        has_database_privilege(current_user,current_database(),'CREATE,TEMPORARY') OR
        has_schema_privilege(current_user,'public','CREATE')''').fetchone()[0]:
        raise ValueError('Backup role has elevated privileges')
    violations = connection.execute('''SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','S') AND (
        CASE WHEN c.relkind='S' THEN
            NOT has_sequence_privilege(current_user,c.oid,'SELECT') OR has_sequence_privilege(current_user,c.oid,'USAGE,UPDATE')
        ELSE NOT has_table_privilege(current_user,c.oid,'SELECT') OR c.relrowsecurity
            OR has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE') END)''').fetchall()
    if violations or connection.execute('SELECT EXISTS(SELECT 1 FROM pg_largeobject_metadata)').fetchone()[0]:
        raise ValueError('Backup coverage or read-only permissions require review')


def fingerprints(connection):
    connection.execute("SET LOCAL TIME ZONE 'UTC'")
    result = {}
    for schema, table in connection.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall():
        digest, count = hashlib.sha256(), 0
        for (row,) in connection.execute(sql.SQL('SELECT to_jsonb(t)::text FROM {}.{} t ORDER BY to_jsonb(t)::text COLLATE "C"').format(
                sql.Identifier(schema), sql.Identifier(table))):
            encoded = row.encode('utf-8')
            digest.update(struct.pack('!Q', len(encoded))); digest.update(encoded); count += 1
        result[f'{schema}.{table}'] = {'rows': count, 'sha256': digest.hexdigest()}
    return result


def create_backup(config, public_pem, output_directory, *, pg_dump='pg_dump', isolated_test=False):
    public_key(public_pem)  # Validate before connecting to the database.
    if isolated_test:
        if (config.get('host') != '127.0.0.1' or int(config['port']) == 5432
                or not config['dbname'].startswith(('backup_fixture_', 'test_club_activation_'))):
            raise ValueError('Test backups require a disposable local database')
    elif config.get('user') != ROLE or config.get('sslmode') != 'verify-full' or not config.get('host', '').endswith('.neon.tech'):
        raise ValueError('Unexpected backup source')
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    with temporary_workdir() as temporary:
        dump_path = Path(temporary)/'database.dump'
        with psycopg.connect(**config, autocommit=True) as connection:
            with connection.transaction():
                connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                connection.execute("SET LOCAL statement_timeout='120s'")
                verify_reader(connection)
                version = int(connection.execute('SHOW server_version_num').fetchone()[0])
                if not 180000 <= version < 190000:
                    raise ValueError('This backup procedure is verified for PostgreSQL 18')
                snapshot = connection.execute('SELECT pg_export_snapshot()').fetchone()[0]
                command = [str(pg_dump), '--format=custom', '--no-owner', '--no-privileges', '--no-comments',
                           '--schema=public', '--no-password', '--lock-wait-timeout=5s',
                           '--snapshot='+snapshot, '--file='+str(dump_path)]
                process = subprocess.run(command, env=pg_environment(config), stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                if process.returncode:
                    raise RuntimeError('PostgreSQL export failed; no credentials or server messages are logged')
                if dump_path.stat().st_size > MAX_BYTES:
                    raise ValueError('Database export exceeds MVP storage bound')
                manifest = {'format': 1, 'schema': 'public', 'server_version': version,
                    'created_at': datetime.now(timezone.utc).isoformat(), 'tables': fingerprints(connection),
                    'source_commit': os.environ.get('GITHUB_SHA', 'local-verification')}
                payload = encrypt_archive(dump_path.read_bytes(), manifest, public_pem)
        filename = 'club-ayuwn-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]+'.aybkp'
        destination = output_directory/filename
        with destination.open('xb') as stream:
            stream.write(payload)
        digest = hashlib.sha256(payload).hexdigest()
        destination.with_suffix('.aybkp.sha256').write_text(digest+'  '+filename+'\n', encoding='ascii')
        return {'status': 'backup_created', 'file': filename, 'encrypted_bytes': len(payload),
                'sha256': digest, 'tables': len(manifest['tables']), 'key_id': key_id(public_key(public_pem))}


def safe_failure(error):
    """Report only a fixed stage and code location, never exception text or locals."""
    stages = {
        'neon_config': 'database_configuration',
        'public_key': 'public_key_configuration',
        'verify_reader': 'database_privileges',
        'fingerprints': 'snapshot_verification',
        'encrypt_archive': 'archive_encryption',
        'create_backup': 'database_export',
        'temporary_workdir': 'temporary_files',
        'generate_keys': 'recovery_key_generation',
    }
    frames = traceback.extract_tb(error.__traceback__)
    frame = next((item for item in reversed(frames)
                  if Path(item.filename).resolve() == Path(__file__).resolve() and item.name in stages), None)
    return {'status': 'backup_failed', 'error': type(error).__name__,
            'stage': stages[frame.name] if frame else 'unexpected_failure',
            'location': f'backup_tool.py:{frame.lineno}' if frame else 'unavailable'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    keygen = commands.add_parser('keygen')
    keygen.add_argument('--directory', required=True, type=Path)
    create = commands.add_parser('create')
    create.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.command == 'keygen':
        password = getpass.getpass('Frase de recuperación (mínimo 15 caracteres; no se muestra): ')
        if password != getpass.getpass('Repítela: '):
            raise ValueError('Passphrases do not match')
        identifier = generate_keys(args.directory, password)
        print(json.dumps({'status': 'keys_created', 'directory': str(args.directory), 'key_id': identifier}))
    else:
        config = neon_config(os.environ.get('DATABASE_BACKUP_URL', ''))
        print(json.dumps(create_backup(config, os.environ.get('DATABASE_BACKUP_PUBLIC_KEY', '').encode(), args.output)))


if __name__ == '__main__':
    try:
        main()
    except FileExistsError as error:
        if len(sys.argv)>1 and sys.argv[1]=='keygen':
            print('Ya existen claves en esa carpeta. Se conservaron sin modificarlas; no necesitas generarlas otra vez.')
        else:
            print(json.dumps(safe_failure(error)))
        raise SystemExit(1) from None
    except Exception as error:
        print(json.dumps(safe_failure(error)))
        if len(sys.argv)>1 and sys.argv[1]=='keygen':
            print('Usa una frase de al menos 15 caracteres, repítela igual y elige una carpeta fuera del proyecto.')
        raise SystemExit(1) from None
