# Respaldos cifrados de PostgreSQL

## Alcance y estado

Copia lógica cifrada de las tablas del esquema `public` de `neondb`,
independiente del almacenamiento de Neon y del equipo Windows.

Desde el 02/12/2026, el workflow operativo y sus secretos están separados en
[`PierreCaresUribe/club-ayuwn-backups`](https://github.com/PierreCaresUribe/club-ayuwn-backups),
un repositorio **privado**. Los artefactos de un repositorio público son
descargables por sus lectores; por eso el portafolio ya no publica respaldos,
aunque estén cifrados. La copia pública de `backup_tool.py` sigue disponible para
revisión académica, y el workflow público solo informa la nueva ubicación.

La migración conserva las claves de recuperación y el rol lector originales.
Las copias anteriores se preservan como archivos cifrados en una publicación
privada y en otra copia local, verificando sus SHA-256 antes de retirarlas del
repositorio público. No se altera PostgreSQL ni la conexión operativa de Render.
La programación privada se habilita después de verificar un respaldo manual
exitoso en su nueva ubicación; el ensayo de restauración sigue siendo una
comprobación independiente. No se modifican los informes 1/2.

La copia anterior de Windows usa DPAPI y depende del mismo perfil. Este formato
portable usa una clave RSA-4096 y una frase de recuperación elegida por Pierre.
La clave privada se guarda cifrada con esa frase y nunca se entrega al workflow.

## Funcionamiento

1. GitHub Actions ejecuta `.github/workflows/database-backup.yml` del repositorio
   privado de respaldos, solo desde
   `main`, manualmente o diariamente a las 07:47 UTC cuando se habilita.
2. PostgreSQL 18 exporta mediante conexión directa, TLS con certificado validado
   y channel binding. Usa un rol exclusivo `club_ayuwn_backup`, sin membresías,
   propiedad, facultades administrativas ni escritura sobre tablas/secuencias.
   Se rechazan conexiones operativas o de propietario para hacer la copia.
3. `pg_dump` y las huellas SHA-256 por tabla comparten un snapshot de solo lectura.
   La copia incluye estructura, datos, secuencias, índices, restricciones y
   disparadores del esquema. Las filas se comprueban después de restaurarlas.
4. El volcado y el manifiesto se cifran con AES-256-GCM; la clave aleatoria de
   cada archivo se envuelve con RSA-OAEP-SHA256. Se autentican también los
   parámetros del formato. Una alteración, clave o frase equivocada impide abrirlo.
5. Solo se sube `.aybkp` y su SHA-256, nunca el volcado legible, la clave privada,
   la frase ni las variables de Render. Los temporales se eliminan al finalizar.

Se usan algoritmos de la biblioteca `cryptography`, ya presente en el proyecto;
el contenedor del respaldo tiene formato propio versionado, no una certificación
externa. El cifrado protege confidencialidad e integridad del contenido cifrado;
la procedencia se comprueba descargando el artefacto de un workflow/commit confiable.
La clave pública no es una firma del origen.

## Retención y límites

Cada artefacto dura **7 días**. El archivo lógico se limita a **32 MiB**, adecuado
para este prototipo; si se supera, falla sin subir una copia parcial. Siete copias
de ese tamaño ocuparían aproximadamente 224 MiB, además de otros artefactos.
Esto consume los cupos de Actions/almacenamiento de la cuenta de GitHub; no crea
un servicio de pago ni garantiza disponibilidad o cupos gratuitos ilimitados.
Los artefactos pueden perderse si se borra el workflow/run/repositorio: descargar
y conservar periódicamente otra copia cifrada fuera de GitHub.

El cron no constituye un SLA. No afirmar RPO/RTO garantizados. La pérdida máxima
objetivo entre ejecuciones exitosas es aproximadamente un día, pero debe
supervisarse la última copia y ensayarse la recuperación. Un fallo se ve en
Actions y debe atenderse; no hay alerta externa independiente implementada.

## Configuración gradual

### 1. Crear y custodiar las claves

En PowerShell del PC, desde la raíz del proyecto:

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn"
.\.venv\Scripts\python.exe -B .\backend\backup_tool.py keygen --directory "C:\Users\Pier\Documents\ClubAyuwn-recuperacion"
```

Introducir dos veces una frase de al menos 15 caracteres, no enviada por chat.
Se generan `recuperacion.pem` (privada cifrada) y `publica.pem`. El comando rechaza
claves dentro del repositorio y no sobrescribe claves anteriores. Conservar la
privada en otra ubicación segura, por ejemplo un pendrive protegido; guardar
la frase por separado. Perder ambas o la frase impide recuperar las copias.
No eliminar claves antiguas mientras haya respaldos cifrados con ellas.

### 2. Crear el rol lector

`configure_backup_reader.py` pide de forma oculta la URL DIRECTA del propietario
`neondb_owner`. Crea un rol nuevo, concede CONNECT/USAGE/SELECT y permisos SELECT
por defecto para las tablas y secuencias futuras del propietario. No cambia
credenciales de Render ni de otros roles; se detiene si el rol ya existe.
Verifica la conexión lectora y copia su URL al portapapeles, sin mostrarla.
Antes de usarlo con Neon, revisar la prueba del mismo procedimiento en aislamiento.

```powershell
.\.venv\Scripts\python.exe -B .\backend\configure_backup_reader.py
```

Guardar el contenido del portapapeles como **Actions secret** `DATABASE_BACKUP_URL`
**exclusivamente en el repositorio privado de respaldos**.
Nunca usar `DATABASE_MIGRATION_URL` como secret de este workflow.

La conexión del lector también se conserva cifrada con DPAPI para el usuario
actual de Windows, en `%LOCALAPPDATA%\ClubAyuwn\backup-reader.dpapi`.
Esta caché local no contiene la clave privada de los respaldos y no se sube a
GitHub. Si se pierde el portapapeles después de crearla, volver a copiar sin
conectar a Neon ni cambiar contraseñas:

```powershell
.\.venv\Scripts\python.exe -B .\backend\configure_backup_reader.py --copy-existing
```

Para recuperar una conexión anterior que no se guardó en esa caché, usar
`--recover-connection`: pide de nuevo la URL del propietario y renueva **solo**
la contraseña de `club_ayuwn_backup`, sin cambiar sus permisos ni los usuarios
de Render. Si ya había un secret en GitHub, actualizarlo con la nueva conexión.

### 3. Configurar la clave pública y verificar

En el repositorio privado, copiar el contenido de `publica.pem` (solo pública) a la **Actions variable**
`DATABASE_BACKUP_PUBLIC_KEY`. Actualizar allí el exportador y el workflow, y ejecutar
«Respaldo cifrado de PostgreSQL» manualmente. No requiere deploy de Render.
Descargar y descomprimir el artefacto. Conservar el archivo `.aybkp` y su SHA-256.

### 4. Ensayar la recuperación y luego habilitar

```powershell
.\.venv\Scripts\python.exe -B .\backend\restore_backup_check.py --backup "RUTA\archivo.aybkp" --private-key "C:\Users\Pier\Documents\ClubAyuwn-recuperacion\recuperacion.pem"
```

El verificador pide la frase sin mostrarla. No acepta una URL de destino:
crea un PostgreSQL nuevo en loopback y puerto aleatorio distinto de 5432,
restaura con un usuario sin privilegios de superusuario, compara todas las tablas
y huellas, detiene el proceso y elimina los temporales. Nunca restaura sobre Neon
ni sobre la base de trabajo. Registrar el resultado y su tiempo real.

Solo después de esa prueba, crear en el repositorio privado la **Actions variable**
`DATABASE_BACKUP_ENABLED=true`. Revisar periódicamente la última ejecución
exitosa y repetir la restauración después de cambios importantes de esquema.

## Qué no resuelve

- No contiene roles PostgreSQL globales ni contraseñas de conexión/variables del
  proveedor. Un desastre completo requiere recrear la configuración de Render,
  sus secretos, Firebase y Flow por separado desde sus custodias autorizadas.
- No respalda archivos externos: actualmente no hay certificados médicos adjuntos
  ni almacenamiento de documentos de alumnas en este flujo.
- Restaura sin propietarios ni ACL originales. El arranque habitual de Render
  deberá reconstruir/verificar privilegios operativos; no convertir al usuario
  operativo en propietario para recuperar el servicio.
- No reemplaza una recuperación productiva planificada: no conmuta tráfico ni
  decide cómo conciliar pagos que Flow confirmó después del snapshot. Esa
  recuperación requiere pausar operaciones, revisar pagos y revocar/reemitir
  sesiones o códigos cuando cambien los secretos.
- Si se cambian de región/proveedor/versión mayor, aparecen otros esquemas,
  large objects o políticas RLS, revisar y adaptar el procedimiento antes de
  afirmar que cubre esos componentes.

Fuentes: [pg_dump de PostgreSQL 18](https://www.postgresql.org/docs/18/app-pgdump.html),
[volcados consistentes](https://www.postgresql.org/docs/18/backup-dump.html),
[artefactos de GitHub](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts),
[upload-artifact](https://github.com/actions/upload-artifact).


## Mantenimiento de la separación pública/privada

- Los Secrets `DATABASE_BACKUP_URL` y la variable `DATABASE_BACKUP_PUBLIC_KEY`
  corresponden únicamente al repositorio privado. El repositorio público conserva
  sus otras tareas de mensualidades, conciliación Flow y notificaciones sin cambios.
- La copia privada del exportador parte del commit público `ea803ed`. Si cambia
  el formato de respaldo, sus dependencias o el rol lector, actualizar también
  los dos archivos privados `backend/backup_tool.py` y
  `backend/requirements-backup.txt`, verificar un respaldo y ensayar restauración.
- Los siete días de retención corresponden a los artefactos de las ejecuciones
  nuevas. La publicación privada de migración conserva las copias anteriores;
  no contiene la clave privada de recuperación ni su frase.
- GitHub Actions privado consume el cupo de minutos/almacenamiento de la cuenta.
  Revisar el consumo y la última copia exitosa; no afirmar disponibilidad ilimitada.
