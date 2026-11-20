# Demostración en Render y Neon

Preparación del prototipo. Este archivo y `render.yaml` no crean cuentas,
servicios ni bases externas. No declarar el despliegue verificado hasta probar
la URL real y ambos dispositivos. Mantener exclusivamente datos ficticios.

## Entornos separados

- PC: `config.settings`, PostgreSQL local y `.env` ignorado por Git.
- Render: `config.settings_render`, sin lectura del `.env` del PC y sin fallback
  a PostgreSQL local. `DEBUG=False`, host explícito, cookies seguras, redirección
  a HTTPS y una URL canónica para activación. Si Render intenta usar el perfil
  local, el arranque falla.
- Neon: base de demostración independiente. No copiar claves, sesiones ni
  contraseñas de la base local. Mantener esta última como entorno de trabajo.

## Configuración prevista

Crear cuentas Free en ambos proveedores. Crear la base en Neon y el servicio
web Free de Render. Elegir el Blueprint `backend/render.yaml`, conservando la
raíz del repositorio como directorio del servicio (no poner `backend` como Root
Directory). El Blueprint no crea PostgreSQL de Render ni componentes de pago.
Se desactivan los despliegues automáticos por commits.

Variables privadas que se introducen únicamente en el proveedor:

| Variable | Uso |
|---|---|
| `DATABASE_URL` | Conexión **directa** de Neon con el rol operativo limitado. No compartir por chat. |
| `DATABASE_MIGRATION_URL` | Conexión directa a la misma base con su propietario, exclusivamente para el arranque y las migraciones. |
| `DJANGO_SECRET_KEY` | Secreto nuevo aleatorio, al menos 50 caracteres. No reutilizar el local. |
| `JWT_SIGNING_KEY` | Render genera un secreto independiente de 256 bits. |
| `CLUB_INITIAL_ADMIN_USERNAME` | `admin_demo`, cuenta administradora de esta base. |
| `CLUB_INITIAL_ADMIN_PASSWORD` | Contraseña elegida por el titular, validada por la política existente; no se imprime ni se fija en el código. |

`RENDER_EXTERNAL_HOSTNAME` lo establece Render. Se usa exclusivamente para el
host y la URL `https://<servicio>.onrender.com/activar/`; nunca se deriva de Host
recibido en una petición. El perfil inicial no admite dominios personalizados.

La conexión PostgreSQL exige `sslmode=verify-full`, el archivo de autoridades
de confianza de `certifi` como `sslrootcert` explícito y `channel_binding=require`.
La versión de certifi se fija en requirements.txt para usar la misma colección
de CA en el PC y en Render, sin depender de las rutas de OpenSSL de cada
distribución binaria. Mantener esa dependencia actualizada. No se permite elegir
otra CA ni reducir TLS desde la URL; las opciones arbitrarias se rechazan.

Ambos usuarios de **Neon real** se comprobaron desde el PC con el archivo de CA
explícito y con las rutas de confianza predeterminadas de OpenSSL deliberadamente
inexistentes. Una CA no relacionada fue rechazada. Esto no sustituye comprobar
el arranque y los valores privados efectivamente configurados en Render.

Antes de publicar, crear un rol operativo mediante SQL, con LOGIN, NOINHERIT,
NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION y NOBYPASSRLS, una contraseña
aleatoria independiente y ninguna membresía en otros roles. No usar el rol
`neondb_owner` en `DATABASE_URL`. La creación de roles mediante la consola o la
API de Neon puede añadir `neon_superuser`; el arranque rechaza esa membresía.
No crear el rol operativo automáticamente al atender peticiones.

Las dos conexiones deben usar el mismo servidor y base, con usuarios distintos.
El rol operativo no puede ser propietario de bases, esquemas o tablas. Después
de migrar se conceden CONNECT, USAGE del esquema, operaciones SELECT/INSERT/
UPDATE/DELETE sobre las tablas y uso/lectura de las secuencias. El registro
`django_migrations` queda solo de lectura para ese rol. No se concede TRUNCATE,
CREATE, administración de roles ni propiedad del esquema.

El ajuste revoca CREATE del esquema public y TEMPORARY de la base a PUBLIC,
porque esos permisos se aplicarían también al usuario limitado. Esto se ejecuta
solo en la base independiente de demostración; no reutilizar esta configuración
sin revisión en una base compartida por otras aplicaciones.

## Arranque inicial y reinicios

El build instala `backend/requirements-render.txt` y reúne los archivos
estáticos. `start_render.py` serializa las migraciones mediante un bloqueo de
sesión de PostgreSQL. Las comprobaciones usan la configuración operativa;
migraciones y alta del primer administrador se ejecutan en procesos separados
con la conexión propietaria. Después se ajustan permisos y se comprueba la
conexión operativa. Cualquier fallo impide iniciar Gunicorn.

El proceso sustituye su entorno antes de iniciar Gunicorn: elimina
`DATABASE_MIGRATION_URL` y `CLUB_INITIAL_ADMIN_PASSWORD`. Los workers reciben
solamente la conexión limitada, las claves de la aplicación y el resto de
configuración ordinaria. Las variables administrativas siguen gestionadas en
Render y no deben exponerse mediante otras herramientas o endpoints. Esto no
equivale a aislamiento frente al administrador de la plataforma ni a una
garantía frente a ejecución arbitraria de código en el entorno de alojamiento.

No usa `runserver`; inicia Gunicorn en Render Linux con un worker y dos hilos.
El arranque de Gunicorn en Linux todavía requiere la validación del proveedor.

Si falla una operación de base, el arranque registra solo la etapa, una categoría
de error y un SQLSTATE válido. Nunca imprime el mensaje original del servidor,
la URL de conexión ni las contraseñas. Categorías como TLS_CERTIFICATE_ERROR o
AUTHENTICATION_FAILED permiten revisar el problema sin publicar credenciales.

`initialize_render_admin` solo funciona con el perfil de Render. Crea un único
administrador con contraseña hasheada y auditoría; nunca promueve cuentas
ordinarias ni restablece contraseñas al reiniciar. Rechaza administradores
adicionales. Si no existe administración y falta el secreto inicial, el arranque
se detiene. Tras comprobar el primer login, retirar el secreto inicial del
entorno de Render. Los reinicios posteriores conservan la cuenta existente.

`/healthz/` comprueba que el proceso responde. No revela configuración y no
consulta PostgreSQL para evitar mantener innecesariamente despierto Neon.
La disponibilidad de la base se verifica por separado con las funciones reales.

## App móvil

Todos los módulos operativos usan `mobile/lib/api_config.dart`. La dirección
pública se introduce al compilar mediante `API_BASE_URL`; no es un secreto.

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
flutter build apk --release --dart-define=API_BASE_URL=https://NOMBRE-REAL.onrender.com
```

El comando es una referencia para cuando exista la URL real. **No se ha
ejecutado una compilación ARM/release ni instalado esta versión en el celular.**
La app de entrega rechaza HTTP, direcciones con credenciales y configuración
ausente. El modo debug conserva HTTP únicamente para localhost, 127.0.0.1 y el
alias del emulador; nunca para un servidor público. Login, logout y operaciones
con credenciales no siguen redirecciones. El archivo antiguo no usado
`prueba_conexion.dart` no forma parte de los módulos operativos ni se modifica.

## Comprobaciones antes de dar por disponible la demostración

1. Build y arranque reales, migraciones, TLS con Neon y rol operativo revisado.
2. HTTPS y cabeceras del proxy Render, incluida prueba de suplantación de IP.
   El perfil Render prepara resolución de cliente mediante metadata de su borde,
   con fallback a REMOTE_ADDR. Véase [CLIENT_ADDRESS.md](CLIENT_ADDRESS.md) para
   la frontera de confianza y las pruebas. **No declarar validado el límite por
   IP real en nube antes de verificar el despliegue.** También queda pendiente
   completar el límite independiente por IP en login; Axes conserva el bloqueo
   existente por usuario más IP.
3. Login del administrador, autorizaciones por recurso, activación por URL/QR,
   expiración y revocación usando las direcciones y certificados reales.
4. APK compatible con Android físico y emulador, con la misma API HTTPS.
5. Respaldo externo y recuperación del entorno de demostración. El respaldo
   DPAPI local del PC no equivale a restauración independiente de la nube.

El HSTS inicial dura una hora. Las advertencias `security.W005` y
`security.W021` son deliberadas: no se aplica a subdominios ni se solicita
preload durante esta demostración. Las demás advertencias se revisan antes
del despliegue; no se declara cumplimiento global OWASP.

Render Free puede dormir tras inactividad y tiene disco efímero; no guardar
allí datos persistentes. Neon Free tiene cuotas. Las credenciales y datos de
alumnas no deben aparecer en logs. El log de acceso registra ruta sin query,
sin cabeceras de autorización ni cuerpos. Correos por API HTTPS son un bloque
pendiente separado: SMTP convencional está restringido en Render Free.

Documentación: [Render Free](https://render.com/docs/free),
[Blueprints](https://render.com/docs/blueprint-spec),
[Neon](https://neon.com/docs/connect/connect-from-any-app),
[Django](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).

## Primer incremento de avisos (HU06)

Se preparó una bandeja persistente en Django/Flutter y el formulario de
publicación. Administración publica avisos generales (cuentas activas del club)
o de un grupo; docentes publican solo para grupos con asignación vigente.
Apoderados leen los generales y los de grupos de alumnas bajo tutela con
facultad de consulta vigente. La visibilidad se reevalúa en lista y detalle.
Al cambiar grupo, tutela o asignación, cambia el acceso a los avisos de grupo.

La publicación guarda autor y fecha del servidor, con un identificador de
reintento único por autor. Repetir el mismo envío devuelve la publicación
existente; cambiar su contenido produce conflicto. Dos solicitudes concurrentes
no crean dos avisos. Las publicaciones conservan su contenido original y no
admiten edición ni borrado físico por API. La pantalla distingue fallo de carga, bandeja vacía y envío
sin confirmación, y permite reintentar este último con la misma identidad.

La etiqueta visible del autor es «Administración» para Súper Admin y el nombre
completo para docentes. La cuenta concreta sigue vinculada al aviso para
trazabilidad; cambiar esa etiqueta no modifica la publicación guardada. Este
formato se aplica también a avisos existentes al volver a consultarlos.

La migración `club.0006_notice` crea una tabla nueva y fue probada en una rama
temporal de Neon con las nueve alumnas ficticias. Se comprobó lectura/escritura
con el rol SQL operativo y rollback del aviso sintético. La base de demostración
no se migra durante ese ensayo. El despliegue de `a452d33` aplicó después la
migración en Render y conservó las nueve alumnas de demostración.

Verificación: 189 pruebas de backend aprobadas (22 de avisos), compilación del
programa Flutter y 14 pruebas de widget aprobadas desde PowerShell de Pierre
(`00:06 +14: All tests passed!`). Se verificaron en la API pública la tabla,
las opciones de publicación del administrador, el rechazo anónimo y logout.
Pierre confirmó publicación desde el emulador y autor `admin_demo`. Para repetir
las pruebas:

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
& "C:\dev\flutter\bin\flutter.bat" test --no-pub --concurrency=1 --reporter expanded "--dart-define=API_BASE_URL=https://club-ayuwn.onrender.com"
```

FCM/push y marcado urgente quedan para otros incrementos de HU06. Esta bandeja
no modifica asistencias ni implementa el aviso de ausencia de HU08. Una
comprobación posterior confirmó persistencia del aviso general y consulta de
lista/detalle con `camila.solis`, cuya API deshabilita las opciones de publicación.
Esa consulta de apoderada fue automatizada; no se presenta como prueba manual de
Pierre. Después confirmó publicación docente y nombre completo visible; una
consulta de solo lectura verificó que el aviso pertenece a Grupo Mañana.
No generar una APK de distribución nueva sin
que Pierre la solicite; continuar con flutter run en el emulador.

## Retiro de avisos

Se preparó `club.0007_notice_withdrawal` y el botón «Retirar aviso» del detalle.
La docente puede retirar sus avisos mientras conserve asignación vigente al
grupo; Administración puede retirar cualquiera. La interfaz usa el permiso
calculado por Django y el servidor revalida autoría, rol, cuenta y asignación
al ejecutar el comando. Una apoderada no puede retirar avisos.

El retiro requiere confirmación y admite un motivo opcional de hasta 300
caracteres. El aviso desaparece de lista y detalle para todos los perfiles,
conservando contenido, autor y fecha originales, junto con quién lo retiró,
cuándo y el motivo. Repetir la petición no cambia ese primer registro. Reintentar
la publicación original no lo restaura. No se implementa restauración ni
borrado físico; una política de eliminación definitiva sigue siendo un asunto
de retención separado.

La migración se probó en una rama temporal de Neon y conservó los dos avisos y
nueve alumnas. El valor predeterminado de motivo se conserva también en SQL para
admitir inserciones de la versión anterior durante el cambio de versión.
Pasaron 203 pruebas de backend, incluidos permisos, restricciones de integridad,
reintentos y concurrencia. Pierre ejecutó las 17 pruebas de widget desde
PowerShell: `00:07 +17: All tests passed!`. Incluyen confirmación de retiro,
cancelación sin solicitud y rechazo sin presentar éxito. Son pruebas con HTTP
simulado. Después del despliegue de `34d8807`, una comprobación de solo lectura
confirmó `club.0007_notice_withdrawal`, las nueve alumnas conservadas y los
permisos de retiro en lista y detalle para administración, docente y apoderada.
Esa comprobación no envió solicitudes de retiro.

Pierre comprobó en el emulador que Natalia puede retirar su aviso y no el de
Administración. Luego publicó otro aviso como Natalia y, con la cuenta
administradora, pudo retirar tanto el aviso administrativo como el docente.
Queda validado este incremento de consulta, publicación y retiro; FCM/push y
urgencia siguen pendientes dentro de HU06. Esta confirmación no acredita una
prueba manual de caducidad de asignaciones ni inspección del registro SQL.

Se muestra «Destinatarios: …» en lista y detalle. Una verificación de solo
lectura confirmó que la publicación manual de Natalia pertenece a Grupo Mañana,
aunque la bandeja combine avisos generales y de grupos.

## Categoría inicial de alumnas

El siguiente incremento de HU03 se describe en `STUDENT_CATEGORIES.md`.
La migración `club.0008_student_category` conserva las fichas existentes sin
asignarles un nivel supuesto. Desplegar backend y usar el formulario Flutter
actualizado: las altas nuevas requieren una categoría del catálogo confirmado.
Los ascensos y evaluaciones de HU05 siguen pendientes.

## Matrícula inicial

`ENROLLMENTS.md` documenta el siguiente incremento de HU03. La migración
`club.0009_initial_enrollment` añade identidad UUID permanente y matrícula
separada, sin cambiar las claves existentes ni inventar fechas de ingreso
históricas. Las altas nuevas crean la matrícula en su transacción y Flutter
muestra su estado. Retiro, suspensión y reincorporación aún no tienen comandos.
