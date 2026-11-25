# Dispositivos por cuenta — backend

Estado al 25/11/2026: vinculación segura preparada en Django. La pantalla Flutter
y la comprobación real del desafío Render → FCM → Android siguen pendientes.
La publicación de avisos todavía no genera notificaciones automáticas.

## Prueba de posesión

El FID es una dirección pública de instalación y no autentica a su propietario.
Conocerlo no permite registrar un dispositivo para otra cuenta ni quitarle su
vinculación. Se aplica el siguiente protocolo desde una sesión Django vigente:

1. Flutter deberá crear un UUID y escuchar mensajes antes de solicitar el desafío.
2. Django crea `DeviceChallenge` con sesión, FID, hash SHA-256 de un secreto aleatorio
   de 256 bits y caducidad de dos minutos. Confirma la transacción antes de HTTP.
3. El secreto viaja únicamente como datos FCM al FID indicado. No se devuelve por
   HTTP ni se almacena en claro. El mensaje no tiene título ni cuerpo visible.
4. Flutter deberá devolver el secreto solo si el UUID coincide con una preparación
   iniciada localmente y la cuenta/pantalla siguen vigentes.
5. Django consume el desafío y crea `NotificationDevice`, ligado a la sesión.
   Cinco fallos agotan ese desafío; cinco preparaciones por cuenta en quince minutos
   limitan el abuso, incluyendo preparaciones hechas con sesiones distintas.

Son parámetros técnicos del prototipo, no políticas institucionales del club.
No hay API que acepte FID/usuario como prueba suficiente de propiedad.
No se envían JWT, nombres, contraseñas o datos de alumnas a Firebase.

## Reintentos y cambios de cuenta

Repetir el UUID de preparación no vuelve a enviar el secreto ni renueva su fecha.
La respuesta indica únicamente el UUID y estado pendiente. Un resultado incierto
de FCM no crea por sí solo un registro ni significa que el mensaje no fue aceptado.
El cliente deberá esperar la prueba y permitir una nueva preparación si no llega.

Repetir una confirmación válida es idempotente mientras siga vigente ese mismo
registro. No renueva su plazo. Una confirmación revocada, expirada o sustituida
no puede reactivarlo. Un desafío anterior no puede recuperar la propiedad después
de una preparación posterior confirmada, incluso si llega tarde desde otra cuenta.

La confirmación usa bloqueo de usuario/sesión y un advisory lock transaccional
de PostgreSQL por FID. La restricción parcial de unicidad permite un solo registro
sin revocar por instalación. El registro anterior se cierra al confirmar el nuevo;
se conserva su fila y sesión. No se modifican fichas, tutelas o permisos por registrar
un teléfono.

## Consentimiento y acceso

El JWT sigue durando cinco minutos y se mantiene en memoria en Flutter.
El consentimiento técnico de notificaciones dura como máximo treinta días y
permite recibir señales genéricas con la aplicación cerrada. No conserva ni renueva
la autenticación para leer datos; una sesión expirada no sirve para registrar otro
dispositivo, confirmar desafíos o consultar recursos.

`eligible_devices()` excluye registros revocados/expirados, usuarios inactivos o
sin rol y sesiones revocadas. Cerrar sesión o recuperar la contraseña invalida
la elegibilidad de sus dispositivos a través de `AuthSession.revoked_at`.
La desactivación por el flujo administrativo ya revoca esas sesiones.
Deshabilitar un FID solo afecta registros del usuario autenticado; no registros
de otras cuentas. Este selector no sustituye la comprobación de tutela/asignación
y autorización sobre cada aviso, que se incorporará al envío automático.

El autenticador especial `JWTLogoutAuthentication` se utiliza exclusivamente en
`LogoutView`. Permite revocar la propia sesión con un token firmado ya expirado,
para evitar que la caducidad de cinco minutos impida deshabilitar el dispositivo.
Conserva validación de firma, algoritmo, emisor, audiencia, sujeto, UUID y fechas.
No modifica `JWTSessionAuthentication`, el autenticador de las APIs de datos,
salvo extraer dos métodos que mantienen sus mismos filtros originales.
La revocación se serializa con confirmación de dispositivo y recuperación.

Una salida sin conexión no garantiza una revocación remota inmediata: el mensaje
existente de Flutter sigue indicando que no pudo confirmarla. Tampoco se puede
retirar una notificación que Google ya haya encolado. Los mensajes serán genéricos
y cualquier detalle seguirá requiriendo autorización vigente en Django.
El ciclo local de Firebase y el cambio de cuenta se completarán en Flutter.

## API

Las tres rutas son POST autenticados, JSON estricto y respuestas `no-store`.
No aceptan un usuario/sesión destino aportado por el cliente ni query parameters.

| Ruta | Cuerpo | Resultado |
|---|---|---|
| `/api/notifications/device/challenge/` | `request_id`, `fid` | 202 pendiente, sin secreto |
| `/api/notifications/device/confirm/` | `request_id`, `nonce` | Registro solo tras prueba válida |
| `/api/notifications/device/disable/` | `fid` | Revoca exclusivamente la propia cuenta |

Se admite Súper Admin, docente y apoderado activos. La pertenencia o rol declarados
por Flutter no participan en las decisiones del servidor.

## Migración y evidencia

`accounts.0010_notification_devices` crea solo las dos tablas operativas e índices
y restricciones. No transforma filas previas. Ensayo aplicado en una rama temporal
de Neon con vencimiento automático: lectura de datos previos, inserciones y
actualizaciones como runtime, rechazo de estados incoherentes y de un segundo
FID activo. Los datos de prueba se revierten. Los nueve registros de alumnas,
avisos, cuentas, matrículas, tutelas y registros financieros se conservan.
Producción permanece sin migrar hasta el despliegue de este bloque.

Las pruebas usan PostgreSQL temporal en otro puerto, sin `CREATEDB` en el rol de
la aplicación, sin enviar mensajes reales y sin modificar la base de trabajo.
Ejecución final enfocada: 71 pruebas aprobadas, ninguna omitida (25 de registro,
17 del transporte, 22 de recuperación y 7 de configuración Render).
Cubren acceso, prueba secreta, límites, caducidad, idempotencia, cambio de cuenta,
revocación, recuperación y una carrera con dos backends PostgreSQL observados
esperando el mismo bloqueo. `makemigrations --check` no detecta cambios pendientes.

No se declara completado HU06 ni el flujo móvil por preparar este backend.
