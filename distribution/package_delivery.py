"""Package tracked source and explicitly selected public build outputs only."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import shutil
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile


@contextmanager
def owned_stage(parent):
    parent = parent.resolve()
    folder = parent/('club-delivery-'+uuid4().hex)
    folder.mkdir(mode=0o755)
    try:
        yield folder
    finally:
        # Remove only the exact directory created here; never a project root or
        # a path supplied as an existing folder by the caller.
        if folder.is_symlink() or folder.resolve().parent != parent or not folder.name.startswith('club-delivery-'):
            raise ValueError('Unsafe staging cleanup destination')
        shutil.rmtree(folder)


def safe_source(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name:
        return False
    forbidden = {'.git', '.venv', 'node_modules', '.dart_tool', '.gradle', '__pycache__',
        'build', 'backups', 'work', 'outputs', 'public', 'output'}
    if any(part in forbidden for part in path.parts):
        return False
    if path.name.startswith('.env') or path.name in ('Cuentas-locales.txt', 'local.properties', 'key.properties'):
        return False
    if path.suffix.lower() in ('.pem', '.key', '.p12', '.pfx', '.jks', '.keystore', '.dpapi', '.aybkp', '.dump', '.apk', '.zip'):
        return False
    if path.suffix.lower() in ('.docx', '.pdf'):
        # Academic source documents are delivered separately by their author.
        return False
    if path.suffix.lower() == '.json' and ('firebase-admin' in name.lower() or 'service-account' in name.lower()):
        return False
    return True


def source_files(root):
    result = subprocess.run(['git', 'ls-files', '-z'], cwd=root, check=True, capture_output=True)
    paths = sorted(name for name in result.stdout.decode('utf-8').split('\0') if name and safe_source(name))
    for name in paths:
        path = root / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('A tracked source path is missing or not a regular project file')
        if path.suffix.lower() == '.json':
            try:
                value = json.loads(path.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError):
                continue
            if isinstance(value, dict) and (value.get('type') == 'service_account' or 'private_key' in value):
                raise ValueError('A server credential was found among tracked JSON files')
    required = {'requirements.txt', 'mobile/pubspec.lock', 'backend/manage.py', 'compose.university.yml',
        'distribution/Iniciar.ps1', 'distribution/Dockerfile.api'}
    if not required.issubset(paths):
        raise ValueError('Commit the delivery source files before building the package')
    return paths


def package(root, output, apk, verification):
    root = root.resolve()
    files = source_files(root)
    public = root/'distribution/public'
    if not (public/'index.html').is_file() or not (public/'main.dart.js').is_file():
        raise ValueError('Compile the local demonstration web first')
    if not apk.is_file() or apk.suffix != '.apk':
        raise ValueError('A newly built evaluation APK is required')
    report = json.loads(verification.read_text(encoding='utf-8'))
    if report.get('status') != 'passed' or report.get('target') != 'isolated_local_docker':
        raise ValueError('Successful Docker verification is required before delivery')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    output.mkdir(parents=True, exist_ok=True)
    target = output/f'ClubAyuwn-Entrega-{commit[:8]}.zip'
    if target.exists():
        raise FileExistsError('Refusing to replace an existing delivery archive')
    with owned_stage(output) as temporary:
        stage = temporary/'ClubAyuwn-Entrega'
        stage.mkdir()
        project = stage/'Proyecto'
        for name in files:
            destination = project/name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((root/name).read_bytes())
        for source in sorted(public.rglob('*')):
            if source.is_file():
                if source.is_symlink():
                    raise ValueError('Build assets must be regular files')
                destination = project/'distribution/public'/source.relative_to(public)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(source.read_bytes())
        for name in ('LEEME.txt', 'INICIAR_LOCAL.cmd', 'DETENER_LOCAL.cmd'):
            # Windows command launchers require CRLF when downloaded from Linux CI.
            text = (root/'distribution'/name).read_text(encoding='utf-8').replace('\r\n', '\n')
            (stage/name).write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
        (stage/'ABRIR_SISTEMA_EN_LINEA.url').write_bytes(
            b'[InternetShortcut]\r\nURL=https://club-ayuwn-web.onrender.com\r\n')
        (stage/'Android').mkdir()
        (stage/'Android/ClubAyuwn-evaluacion.apk').write_bytes(apk.read_bytes())
        (stage/'Verificacion-Docker.json').write_bytes(verification.read_bytes())
        with ZipFile(stage/'CodigoFuente.zip', 'w', ZIP_DEFLATED) as source_zip:
            for name in files:
                source_zip.write(root/name, name)
        manifest = {'commit': commit, 'built_at_utc': datetime.now(timezone.utc).isoformat(),
            'source_files': len(files), 'developer_runtime_files_included': False,
            'docker_integration': report, 'files': {}}
        for path in sorted(stage.rglob('*')):
            if path.is_file():
                manifest['files'][path.relative_to(stage).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        (stage/'MANIFIESTO.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
        with ZipFile(target, 'w', ZIP_DEFLATED, compresslevel=6) as archive:
            for path in sorted(stage.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(stage.parent).as_posix())
    with target.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    target.with_suffix('.zip.sha256').write_text(f'{digest}  {target.name}\n', encoding='ascii')
    print(json.dumps({'status': 'packaged', 'archive': target.name, 'source_files': len(files),
        'bytes': target.stat().st_size, 'sha256': digest}))
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--output', type=Path, default=Path('distribution/output'))
    parser.add_argument('--apk', type=Path, default=Path('mobile/build/app/outputs/flutter-apk/app-release.apk'))
    parser.add_argument('--verification', type=Path, default=Path('distribution/docker-verification.json'))
    args = parser.parse_args()
    package(args.root, args.output, args.apk, args.verification)
