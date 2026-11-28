"""One-time Windows setup. Credentials are entered privately and copied, never printed."""
import getpass
import argparse
import json
import os
import secrets
from urllib.parse import quote

import psycopg
from backup_tool import ROLE, neon_config, provision_reader, recover_reader_password, verify_reader
from backup_credentials import copy_connection, load_connection, save_connection


def main():
    if os.name != 'nt':
        raise ValueError('This clipboard setup helper is for the existing Windows workstation')
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--recover-connection', action='store_true', help='Renovar solo la contraseña del lector de respaldo')
    modes.add_argument('--copy-existing', action='store_true', help='Volver a copiar desde el archivo local cifrado, sin conectar ni cambiar contraseñas')
    args = parser.parse_args()
    if args.copy_existing:
        copy_connection(load_connection())
        print('Conexion de respaldo copiada otra vez. No se modifico ninguna contraseña.')
        print('Pegala directamente en el secret DATABASE_BACKUP_URL de GitHub Actions.')
        return
    value = getpass.getpass('Pega la URL DIRECTA de Neon del propietario neondb_owner (no se muestra): ')
    owner = neon_config(value, role='neondb_owner')
    password = secrets.token_urlsafe(48)
    with psycopg.connect(**owner) as connection:
        connection.execute("SET LOCAL lock_timeout='5s'")
        if args.recover_connection:
            recover_reader_password(connection, password)
        else:
            provision_reader(connection, password)
    reader = {**owner, 'user':ROLE, 'password':password}
    with psycopg.connect(**reader) as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        verify_reader(connection)
    url = f"postgresql://{ROLE}:{quote(password, safe='')}@{owner['host']}:5432/neondb?sslmode=verify-full&channel_binding=require"
    save_connection(url)
    copy_connection(url)
    print('Conexion de respaldo recuperada y verificada como solo lectura.' if args.recover_connection else
          'Rol de respaldo creado y verificado como solo lectura.')
    print('Conexion copiada al portapapeles. Guardala como secret DATABASE_BACKUP_URL en GitHub Actions.')
    print('La conexion operativa de Render no se modifica. No pegues la URL en el chat.')
    print('Si vuelves a perderla, ejecuta este programa con --copy-existing.')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'status':'backup_setup_failed','error':type(error).__name__}))
        print('No se muestran credenciales. Ninguna cuenta operativa de Render se modifica.')
        raise SystemExit(1) from None
