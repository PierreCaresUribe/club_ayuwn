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
| `DATABASE_URL` | Conexión **directa** de Neon, no la dirección `-pooler`. No compartir por chat. |
| `DJANGO_SECRET_KEY` | Secreto nuevo aleatorio, al menos 50 caracteres. No reutilizar el local. |
| `JWT_SIGNING_KEY` | Render genera un secreto independiente de 256 bits. |
| `CLUB_INITIAL_ADMIN_USERNAME` | `admin_demo`, cuenta administradora de esta base. |
| `CLUB_INITIAL_ADMIN_PASSWORD` | Contraseña elegida por el titular, validada por la política existente; no se imprime ni se fija en el código. |

`RENDER_EXTERNAL_HOSTNAME` lo establece Render. Se usa exclusivamente para el
host y la URL `https://<servicio>.onrender.com/activar/`; nunca se deriva de Host
recibido en una petición. El perfil inicial no admite dominios personalizados.

La conexión PostgreSQL exige `sslmode=verify-full`, `sslrootcert=system` y
`channel_binding=require`. Necesita libpq 17 o posterior; la versión fijada de
psycopg-binary incluye libpq 18. Las opciones inseguras o arbitrarias de la URL
se rechazan. La comprobación del certificado de **Neon real** queda pendiente
hasta disponer de las cuentas y credenciales.

Antes de publicar, configurar y comprobar el rol de base adecuado. El rol
propietario usado para migraciones no equivale a un rol operativo de mínimos
privilegios. No afirmar que esta separación ya está implementada por desplegar
el Blueprint.

## Arranque inicial y reinicios

El build instala `backend/requirements-render.txt` y reúne los archivos
estáticos. `start_render.py` serializa las migraciones mediante un bloqueo de
sesión de PostgreSQL, ejecuta comprobaciones y prepara el primer administrador.
No usa `runserver`; inicia Gunicorn en Render Linux con un worker y dos hilos.
El arranque de Gunicorn en Linux todavía requiere la validación del proveedor.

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
   Se conserva REMOTE_ADDR por ahora: los límites pueden agrupar clientes tras
   el proxy. **No declarar validado el límite por IP real en nube.** También
   queda pendiente completar el límite independiente por IP en login; Axes
   conserva el bloqueo existente por usuario más IP.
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
