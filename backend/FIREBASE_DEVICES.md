# Dispositivos por cuenta — backend

Estado al 25/11/2026: vinculación segura preparada en Django y pantalla Flutter
implementada. Pierre confirmó el registro manual real como `admin_demo` y una
consulta posterior de solo lectura encontró su desafío consumido y el dispositivo
ligado a esa misma sesión/FID. La nueva preparación automática tras iniciar sesión
tiene 42 pruebas nativas aprobadas. Pierre reinició la app y confirmó en Android
la vinculación automática al entrar, sin pulsar Activar. Otra consulta de solo
lectura encontró dos pruebas consumidas y un único dispositivo elegible del
administrador de demostración, conservando el registro anterior cerrado.
La publicación de avisos todavía no genera notificaciones automáticas.

## Prueba de posesión

El FID es una dirección pública de instalación y no autentica a su propietario.
Conocerlo no permite registrar un dispositivo para otra cuenta ni quitarle su
vinculación. Se aplica el siguiente protocolo desde una sesión Django vigente:

1. Flutter crea un UUID y escucha mensajes antes de solicitar el desafío.
2. Django crea `DeviceChallenge` con sesión, FID, hash SHA-256 de un secreto aleatorio
   de 256 bits y caducidad de dos minutos. Confirma la transacción antes de HTTP.
3. El secreto viaja únicamente como datos FCM al FID indicado. No se devuelve por
   HTTP ni se almacena en claro. El mensaje no tiene título ni cuerpo visible.
4. Flutter devuelve el secreto solo si el UUID coincide con una preparación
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
El ciclo local y el cambio de cuenta se describen en la integración Flutter.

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
Pierre confirmó el despliegue `668c13f`. Una consulta posterior de solo lectura
confirmó `0010` aplicada en producción, ambas tablas vacías y denegación 401 del
endpoint de desafío sin autenticación. No se enviaron desafíos ni notificaciones.

Las pruebas usan PostgreSQL temporal en otro puerto, sin `CREATEDB` en el rol de
la aplicación, sin enviar mensajes reales y sin modificar la base de trabajo.
Ejecución final enfocada: 71 pruebas aprobadas, ninguna omitida (25 de registro,
17 del transporte, 22 de recuperación y 7 de configuración Render).
Cubren acceso, prueba secreta, límites, caducidad, idempotencia, cambio de cuenta,
revocación, recuperación y una carrera con dos backends PostgreSQL observados
esperando el mismo bloqueo. `makemigrations --check` no detecta cambios pendientes.

## Integración Flutter preparada

El menú de cada rol incluye «Notificaciones». La activación es expresa, no bloquea
el acceso a la API y no solicita copiar identificadores o códigos. La pantalla solo
declara el dispositivo vinculado tras respuesta válida de confirmación de Django.
Un permiso denegado o error deja accesible el resto de la app. Desactivar espera
confirmación remota y conserva una opción de reintento si no pudo comprobarse.

El controlador conserva token, FID y estado de preparación en memoria. El listener
de FCM se instala antes del POST del desafío y acepta únicamente el UUID iniciado
localmente y un secreto con formato correcto. La prueba puede llegar antes del acuse
HTTP. El UUID del acuse y el booleano de la confirmación se comprueban expresamente.
No se muestran cuerpos del proveedor, FID, códigos o tokens en la interfaz.

Al iniciar sesión se limpia cualquier registro SDK anterior. La primera versión
exigía activar desde la pantalla; el flujo automático posterior se describe abajo.
Al salir se
invalida inmediatamente la preparación local y se solicita la desregistración SDK;
el POST habitual de logout revoca su elegibilidad remota. Si una pantalla devuelve
sesión expirada, se intenta también el logout remoto que admite únicamente revocación.
Un cambio de cuenta invalida callbacks y solicita revocación de la sesión anterior.
Las respuestas tardías no restauran el registro ni el menú de la cuenta anterior.

Las operaciones nativas se serializan entre cuentas y controladores y las llamadas
reales del SDK también comparten cola. Un timeout del llamador no extrae una operación
pendiente de esa cola: una desregistración antigua debe finalizar antes del nuevo
registro. Si el SDK queda bloqueado permanentemente, las preparaciones siguientes
fallarán por timeout hasta reiniciar la app; no se afirma poder cancelar una operación
nativa en curso. No se guarda ningún token Django ni dato del club en disco.
El SDK sigue administrando su propio identificador de instalación.

La pantalla puede cerrarse sin que se destruya el controlador del acceso actual.
Una preparación ya solicitada solo continúa para esa misma cuenta; cierre de sesión,
cuenta nueva o destrucción del controlador la invalidan. El contenido de un push
no abre ni autoriza automáticamente datos del club.

Quince escenarios del protocolo ejecutados con Dart, sin Flutter ni Firebase reales:
acuse temprano, mensajes ajenos, ausencia de prueba, permisos, errores y sesión
expirada, respuestas tardías, desactivación incierta, cambio de cuenta y serialización
entre controladores. Se compilan también aplicación y pruebas con el frontend Dart.
Esto no equivale a ejecutar los widgets con el motor Flutter o recibir un desafío real.
El analizador no pudo lanzar su subproceso por la restricción del terminal automático.

Se prepararon inicialmente 19 pruebas nuevas (15 del protocolo compartido y 4 widgets). La ejecución
nativa solicitada incluye las 8 existentes de login/logout y 6 de la prueba Firebase
(33 en total). Esa primera versión no requería paquetes nuevos, APK de distribución o cambios de backend.
Durante la primera ejecución nativa, la preparación de los widgets quedó esperando
un timer de duración cero antes del primer frame. Se eliminaron esas dos esperas:
`pumpWidget` inicia el widget y drena su preparación bajo el reloj de Flutter.
El bloqueo se reprodujo con `fake_async`; los 15 escenarios del protocolo siguen
aprobados. La repetición nativa de las 33 pruebas continúa pendiente.
La siguiente ejecución de Pierre dio 23 aprobadas y 10 fallos: la cola compartida
retenía futuros de otra zona de ejecución y el resultado de la pantalla esperaba
la finalización de una cancelación de stream. Se sustituyó la cadena estática de
futuros por una cola FIFO que ejecuta cada tarea en la zona de su llamador y no
retiene futuros al quedar vacía. El timeout no adelanta una operación física.
La cancelación del listener se solicita inmediatamente sin bloquear la actualización
de la pantalla; siguen aplicándose generación de cuenta y UUID de preparación.

El primer fallo se reprodujo localmente con `flutter_tester.exe`. Después del arreglo,
las mismas tres suites se ejecutaron en procesos separados del motor nativo instalado,
con `AutomatedTestWidgetsFlutterBinding` y `test_api` para ejecutar las declaraciones
originales, sin saltarse casos ni modificar aserciones. Resultados: 19/19 registro,
6/6 prueba Firebase y 8/8 login/logout; 33/33 aprobadas, código de salida cero.
Este lanzador directo evita el subproceso Git bloqueado del CLI; no se afirma haber
ejecutado con éxito el comando `flutter test` del CLI desde el terminal del agente.
Los logs y el lanzador se conservan en el workspace privado, fuera del repositorio.
No hubo conexión real a FCM ni cambios de datos durante esas pruebas.
La primera versión manual requería hot restart (`R`) o volver a ejecutar `flutter run`.

## Permiso y registro automáticos tras iniciar sesión

Decisión de Pierre: solicitar el permiso después del primer inicio de sesión,
preparar automáticamente el dispositivo si ya está concedido y no insistir si
se rechaza. La pantalla Notificaciones queda para consulta, activación expresa
y desactivación. Un error de este servicio no impide usar el menú o entrar a la API.

La solicitud se programa después de dibujar el primer frame del menú. Se captura
el token del acceso y se comprueba que siga siendo el actual antes de comenzar.
El controlador permite un intento automático por sesión y conserva los controles
de generación, UUID, prueba de posesión y autorización remota.

`automaticPermission()` consulta los ajustes actuales: autorizado/provisional
permite registrar, `notDetermined` permite la primera solicitud y denegado/permanente
evita llamar otra vez a `requestPermission` durante la preparación automática.
La implementación Android instalada de `firebase_messaging 17.1.0` ya conserva
su propia marca de solicitud para distinguir esos estados. No se agrega otra
solicitud al instalar o al abrir una app sin autenticar.

La desactivación expresa dentro de la app también debe respetarse al volver a
entrar, aunque Android aún conceda el permiso. Se incorpora el paquete oficial
`shared_preferences 2.5.6` y su API asíncrona: solo escribe el booleano local
`notification_automatic_opt_out_v1`. Es una elección del dispositivo, compartida
entre sus accesos; no almacena cuentas, identificadores, FID, JWT, contraseñas o
datos del club. No es una autoridad de seguridad ni una caché sensible: el permiso
de Android y las comprobaciones de Django siguen siendo obligatorios.

Desactivar guarda esa elección y revoca la vinculación de la cuenta actual; no
restablece el permiso automáticamente en accesos siguientes. Una activación
manual expresa permite volver a preparar el dispositivo. Las lecturas/escrituras
de esa preferencia se serializan. Si falla el almacenamiento, se mantiene la
revocación remota y la interfaz explica que no pudo conservarse la elección.

Se resolvieron las dependencias y lockfile sin actualizar paquetes anteriores.
Se ejecutaron 23 escenarios del protocolo compartido, y con el motor Flutter:
28 pruebas de registro/pantalla, 6 de prueba Firebase y 8 de login/logout,
42 aprobadas, ninguna omitida. Incluyen primera solicitud, rechazo que no se repite,
permiso concedido en accesos nuevos, opt-out de la app, respuestas tardías y login
que permanece utilizable. Se usó el mismo lanzador directo del motor ya descrito.
Pierre confirmó la reconstrucción y el registro automático real con el permiso ya
concedido. El diálogo en instalación nueva y la persistencia del opt-out tras
reiniciar se cubren por las pruebas de lógica, pero no tienen todavía nueva
comprobación manual Android. No se afirma haber revocado el permiso o borrado
datos del emulador para comprobar esos dos casos.

Por el componente nativo nuevo se debe salir de `flutter run` con `q` y volver a
ejecutarlo, permitiendo la reconstrucción y el registro del plugin. Un hot restart
no incorpora ese componente. No requiere otro deploy de Render ni crear una APK
de distribución. Si el permiso ya fue concedido durante las pruebas previas,
no aparecerá otro diálogo: el dispositivo se vinculará automáticamente.

Sigue pendiente el envío de avisos y cancelaciones con audiencia vigente, cola durable
y reintentos. No se declara completada HU06 por preparar registro o interfaz.
