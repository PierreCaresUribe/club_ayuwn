import contextlib
import io
import os
import unittest
from unittest.mock import patch, MagicMock

import backup_credentials as credentials
import configure_backup_reader as setup
from backup_tool import temporary_workdir, recover_reader_password

URL='postgresql://club_ayuwn_backup:synthetic-reader-secret@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=verify-full&channel_binding=require'


class BackupCredentialTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt', 'Actual DPAPI check requires Windows')
    def test_windows_cache_roundtrip_is_encrypted_without_using_clipboard(self):
        with temporary_workdir() as folder:
            path=folder/'reader.dpapi'
            credentials.save_connection(URL,path=path)
            self.assertNotIn(b'synthetic-reader-secret',path.read_bytes())
            self.assertEqual(credentials.load_connection(path=path),URL)

    def test_invalid_cache_is_rejected_without_decryption(self):
        with temporary_workdir() as folder, patch.object(credentials,'protect') as protect:
            path=folder/'invalid';path.write_bytes(b'invalid')
            with self.assertRaises(ValueError):credentials.load_connection(path=path)
            protect.assert_not_called()

    def test_owner_url_is_never_copied_to_clipboard(self):
        with patch.object(credentials.subprocess,'run') as process:
            with self.assertRaises(ValueError):credentials.copy_connection(URL.replace('club_ayuwn_backup','neondb_owner'))
            process.assert_not_called()

    def test_cached_owner_url_is_rejected(self):
        with temporary_workdir() as folder, patch.object(credentials,'protect',return_value=URL.replace('club_ayuwn_backup','neondb_owner').encode()):
            path=folder/'invalid';path.write_bytes(credentials.HEADER+b'fake')
            with self.assertRaises(ValueError):credentials.load_connection(path=path)

    def test_copy_existing_never_connects_or_prints_connection(self):
        output=io.StringIO()
        with patch('sys.argv',['configure_backup_reader.py','--copy-existing']), \
             patch.object(setup,'load_connection',return_value=URL), \
             patch.object(setup,'copy_connection') as copy, \
             patch.object(setup.psycopg,'connect') as connect, contextlib.redirect_stdout(output):
            setup.main()
        copy.assert_called_once_with(URL)
        connect.assert_not_called()
        self.assertNotIn('synthetic-reader-secret',output.getvalue())
        self.assertNotIn('postgresql://',output.getvalue())

    def test_elevated_backup_role_cannot_be_rotated(self):
        connection=MagicMock()
        connection.execute.return_value.fetchone.return_value=(True,True,False,False,False,False)
        with self.assertRaises(ValueError):recover_reader_password(connection,'synthetic-new-password')
        self.assertEqual(connection.execute.call_count,1)
