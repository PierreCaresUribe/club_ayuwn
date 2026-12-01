import importlib.util
import json
from pathlib import Path
from tempfile import gettempdir
import unittest
from unittest.mock import patch
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location('package_delivery', Path(__file__).with_name('package_delivery.py'))
delivery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)


class PackageSourcePolicyTests(unittest.TestCase):
    def test_rejects_secrets_caches_and_private_runtime_files(self):
        for name in ('.env', 'backend/.env.local', '.git/config', '.venv/a.py',
                'distribution/.env', 'distribution/Cuentas-locales.txt', 'private.pem',
                'mobile/android/key.properties', 'mobile/android/local.properties',
                'mobile/build/app.apk', 'backups/a.dpapi', 'work/operator.py',
                '../outside.py', '/absolute.py', 'firebase-admin-secret.json',
                'distribution/public/main.dart.js', 'Informe 2.docx'):
            with self.subTest(name=name):
                self.assertFalse(delivery.safe_source(name))

    def test_keeps_actual_source_dependencies_and_public_client_config(self):
        for name in ('requirements.txt', 'backend/requirements-render.txt',
                'backend/club/models.py', 'mobile/pubspec.lock', 'mobile/lib/main.dart',
                'mobile/android/app/google-services.json', 'compose.university.yml',
                '.github/workflows/university-delivery.yml', 'distribution/Iniciar.ps1'):
            with self.subTest(name=name):
                self.assertTrue(delivery.safe_source(name))

    def test_complete_archive_keeps_generated_secrets_out(self):
        with delivery.owned_stage(Path(gettempdir())) as root:
            files = ['backend/manage.py', 'requirements.txt', 'mobile/pubspec.lock',
                'compose.university.yml', 'distribution/Dockerfile.api',
                'distribution/Iniciar.ps1', 'distribution/LEEME.txt',
                'distribution/INICIAR_LOCAL.cmd', 'distribution/DETENER_LOCAL.cmd']
            for name in files:
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('synthetic source\n', encoding='utf-8')
            for name in ('index.html', 'main.dart.js'):
                path = root/'distribution/public'/name
                path.parent.mkdir(exist_ok=True)
                path.write_text('synthetic compiled asset', encoding='utf-8')
            (root/'distribution/.env').write_text('MUST_NOT_BE_PACKAGED=secret')
            (root/'distribution/Cuentas-locales.txt').write_text('MUST_NOT_BE_PACKAGED')
            apk = root/'test.apk'
            apk.write_bytes(b'synthetic-apk')
            verification = root/'verification.json'
            verification.write_text(json.dumps({'status': 'passed', 'target': 'isolated_local_docker'}))
            with patch.object(delivery, 'source_files', return_value=files), patch.object(
                    delivery.subprocess, 'check_output', return_value='abc123456789\n'):
                archive = delivery.package(root, root/'output', apk, verification)
            with ZipFile(archive) as bundle:
                names = bundle.namelist()
                self.assertIn('ClubAyuwn-Entrega/CodigoFuente.zip', names)
                self.assertIn('ClubAyuwn-Entrega/Android/ClubAyuwn-evaluacion.apk', names)
                self.assertFalse(any(name.endswith('/.env') or 'Cuentas-locales' in name for name in names))
                self.assertNotIn(b'MUST_NOT_BE_PACKAGED', b''.join(bundle.read(name) for name in names))
                manifest = json.loads(bundle.read('ClubAyuwn-Entrega/MANIFIESTO.json'))
                self.assertEqual(manifest['source_files'], len(files))
            self.assertTrue(archive.with_suffix('.zip.sha256').is_file())


if __name__ == '__main__':
    unittest.main()
