import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.exceptions import InvalidTag

import backup_tool as backup


class BackupFormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = 'Frase ficticia para las pruebas 2026'
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        cls.pem = cls.private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(cls.password.encode()))
        cls.public = cls.private.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo)
        cls.manifest = {'format':1, 'schema':'public', 'server_version':180006,
            'tables':{'public.example':{'rows':1, 'sha256':'a'*64}}}

    def payload(self):
        return backup.encrypt_archive(b'PGDMP-datos-ficticios', self.manifest, self.public)

    def test_roundtrip_encrypts_dump_and_manifest(self):
        payload = self.payload()
        self.assertNotIn(b'datos-ficticios', payload)
        self.assertNotIn(b'public.example', payload)
        dump, manifest = backup.decrypt_archive(payload, self.pem, self.password)
        self.assertEqual(dump, b'PGDMP-datos-ficticios')
        self.assertEqual(manifest['tables'], self.manifest['tables'])

    def test_tampered_ciphertext_is_rejected(self):
        payload = bytearray(self.payload()); payload[-1] ^= 1
        with self.assertRaises(InvalidTag): backup.decrypt_archive(bytes(payload), self.pem, self.password)

    def test_truncated_archive_is_rejected(self):
        with self.assertRaises(InvalidTag): backup.decrypt_archive(self.payload()[:-30], self.pem, self.password)

    def test_wrong_passphrase_does_not_decrypt(self):
        with self.assertRaises(ValueError): backup.decrypt_archive(self.payload(), self.pem, 'otra frase ficticia')

    def test_wrong_private_key_is_rejected(self):
        other = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        pem = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(self.password.encode()))
        with self.assertRaises(ValueError): backup.decrypt_archive(self.payload(), pem, self.password)

    def test_encryption_is_randomized(self):
        self.assertNotEqual(self.payload(), self.payload())

    def test_non_rsa_or_small_keys_are_rejected(self):
        for key in (ec.generate_private_key(ec.SECP256R1()).public_key(),
                    rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()):
            pem = key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
            with self.assertRaises(ValueError): backup.public_key(pem)

    def test_invalid_dump_and_storage_bound_are_rejected(self):
        with self.assertRaises(ValueError): backup.encrypt_archive(b'plain SQL', self.manifest, self.public)
        with patch.object(backup, 'MAX_BYTES', 8):
            with self.assertRaises(ValueError): self.payload()

    def test_header_change_is_not_accepted(self):
        payload = self.payload().replace(b'AES-256-GCM', b'AES-128-GCM')
        with self.assertRaises(ValueError): backup.decrypt_archive(payload, self.pem, self.password)

    def test_manifest_with_unexpected_table_name_is_rejected(self):
        payload = backup.encrypt_archive(b'PGDMP-fake', {**self.manifest,
            'tables':{'../outside':{'rows':1,'sha256':'a'*64}}}, self.public)
        with self.assertRaises(ValueError): backup.decrypt_archive(payload, self.pem, self.password)

    def test_keys_are_encrypted_portable_and_never_overwritten(self):
        with backup.temporary_workdir() as temporary:
            folder = Path(temporary)/'keys'
            backup.generate_keys(folder, self.password)
            original = (folder/'recuperacion.pem').read_bytes()
            self.assertIn(b'ENCRYPTED PRIVATE KEY', original)
            with self.assertRaises(FileExistsError): backup.generate_keys(folder, self.password)
            self.assertEqual((folder/'recuperacion.pem').read_bytes(), original)

    def test_private_key_cannot_be_generated_inside_repository(self):
        with self.assertRaises(ValueError): backup.generate_keys(backup.REPO/'.backup-keys', self.password)

    def test_backup_connection_rejects_owner_pooler_and_tls_downgrade(self):
        prefix = 'postgresql://club_ayuwn_backup:synthetic@ep-example.us-east-2.aws.neon.tech/neondb'
        self.assertEqual(backup.neon_config(prefix)['sslmode'], 'verify-full')
        for value in (prefix.replace('club_ayuwn_backup','neondb_owner'),
                      prefix.replace('ep-example.','ep-example-pooler.'),
                      prefix+'?sslmode=disable', prefix+'?channel_binding=disable',
                      prefix+'?sslmode=require&sslmode=verify-full', prefix+'?options=unsafe',
                      prefix.replace('.neon.tech','.example.net')):
            with self.assertRaises(ValueError): backup.neon_config(value)

    def test_pg_environment_does_not_inherit_app_or_private_credentials(self):
        with patch.dict(backup.os.environ, {'PGSERVICE':'unrelated', 'PGHOST':'attacker',
                'JWT_SIGNING_KEY':'synthetic', 'DATABASE_MIGRATION_URL':'synthetic',
                'FLOW_PRODUCTION_SECRET_KEY':'synthetic', 'DATABASE_BACKUP_PRIVATE_KEY':'synthetic'}):
            env = backup.pg_environment({'host':'safe','port':1234,'password':'synthetic-readonly'})
        self.assertEqual(env['PGHOST'], 'safe')
        self.assertNotIn('PGSERVICE', env)
        self.assertNotIn('JWT_SIGNING_KEY', env)
        self.assertNotIn('DATABASE_MIGRATION_URL', env)
        self.assertNotIn('FLOW_PRODUCTION_SECRET_KEY', env)
        self.assertNotIn('DATABASE_BACKUP_PRIVATE_KEY', env)

    def test_wrong_passphrase_never_starts_a_restore_server(self):
        from restore_backup_check import restore_check
        with patch('restore_backup_check.subprocess.Popen') as start:
            with self.assertRaises(ValueError):
                restore_check(self.payload(), self.pem, 'frase incorrecta', Path('/unused'))
            start.assert_not_called()

    def test_failure_report_identifies_connection_without_exposing_credentials(self):
        secret='sentinel-password-must-not-appear'
        try:
            backup.neon_config('postgresql://neondb_owner:'+secret+'@invalid.example/neondb')
        except ValueError as error:
            report=backup.safe_failure(error)
        self.assertEqual(report['stage'],'database_configuration')
        self.assertTrue(report['location'].startswith('backup_tool.py:'))
        self.assertNotIn(secret,json.dumps(report))
        self.assertNotIn('postgresql://',json.dumps(report))

    def test_failure_report_identifies_public_key_without_exposing_value(self):
        try:
            backup.public_key(b'sentinel-invalid-public-key-value')
        except ValueError as error:
            report=backup.safe_failure(error)
        self.assertEqual(report['stage'],'public_key_configuration')
        self.assertNotIn('sentinel',json.dumps(report))


if __name__ == '__main__': unittest.main()
