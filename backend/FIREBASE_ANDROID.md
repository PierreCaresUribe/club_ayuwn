# Firebase Android — preparación de notificaciones HU06

Estado al 25/11/2026: configuración cliente instalada, compilación Dart correcta
y 14 pruebas nativas Flutter aprobadas por Pierre. Compilación Android, registro
de la instalación y recepción real desde Firebase Console confirmados en el emulador.
La publicación de avisos y cancelaciones todavía no envía push desde Django.
El transporte privado del servidor y su diagnóstico OAuth se documentan en
`FIREBASE_SERVER.md`. El registro por cuenta del backend se prepara en
`FIREBASE_DEVICES.md`; la pantalla de desarrollo de prueba no lo usa. La pantalla nueva
«Notificaciones» incorpora ese protocolo, con pruebas nativas y registro manual
real verificados. Su nueva preparación automática tiene pruebas nativas aprobadas
y vinculación real Android confirmada con el permiso concedido; ver `FIREBASE_DEVICES.md`.
La publicación de avisos todavía no genera push automáticamente.

## Configuración

Proyecto Firebase `club-ayuwn-demo`, app Android `com.example.club_ayuwn`.
`mobile/android/app/google-services.json` se copió desde la descarga de Pierre,
comprobando paquete y proyecto. `firebase_android_options.dart` contiene las mismas
opciones públicas, sin claves privadas ni credenciales de administración.
Los identificadores del archivo cliente son
[configuración no secreta](https://firebase.google.com/docs/android/setup#add-config-file).
Las futuras credenciales del servidor requieren un tratamiento privado separado.

Paquetes oficiales fijados: `firebase_core 5.2.0` y `firebase_messaging 17.1.0`,
resueltos con lockfile. Plugin Google Services `4.6.0`. Sin cambios en el ID de
aplicación, AGP, Kotlin, Gradle, Django, PostgreSQL o autenticación.
Se conservan Render para la API y Neon para los datos del club.

El archivo de opciones se genera a partir del JSON, con valores explícitos para
Android. Se inicializa Firebase al arrancar en Android; un fallo tiene espera
limitada y no impide continuar con el acceso a la API. Las otras plataformas
no intentan inicializar este cliente Android.

## Prueba controlada

La pantalla «Prueba de notificaciones» aparece solo en desarrollo y en el menú de
Administración. No otorga permisos sobre datos del club: únicamente prueba el
registro de esa instalación local en Firebase. Las clases, roles y tutelas siguen
siendo autorizados por Django, no por este identificador.

El registro se solicita únicamente al pulsar «Preparar prueba», después de pedir
permiso a Android. Analytics y auto-inicialización de Messaging están desactivados
en el manifiesto; se usa registro explícito. Denegar permiso o un error de servicio
deja disponible el resto de la app.

Se utiliza `register()` y `onRegistered`, la interfaz de Firebase Installation ID
(FID) recomendada en la
[guía actual de Flutter Messaging](https://firebase.google.com/docs/cloud-messaging/flutter/get-started).
El listener se instala antes de llamar a registro y se cancela al terminar/fallar.
No se usa la API de token de registro marcada como obsoleta en esa versión.

El FID no se imprime ni se muestra en texto. Solo puede copiarse por una acción
expresa de Administración para pegarlo en Firebase Console. La pantalla conserva
su copia en memoria y la limpia al cerrarse; el SDK administra su identificador
de instalación persistente, que no constituye una sesión Django. No se envían
nombres, contraseñas, JWT, pagos ni datos de alumnas a Firebase en esta prueba.

Una recepción en primer plano muestra únicamente «Mensaje de prueba recibido en
esta pantalla», sin reproducir título, cuerpo ni datos del mensaje recibido. En
segundo plano, Android presenta el texto de la notificación enviada desde consola:
la prueba debe usar exclusivamente un título y mensaje genéricos.

## Evidencia y pasos pendientes

- JSON validado, opciones Dart coherentes, dependencias y APIs instaladas comprobadas.
- Aplicación y seis pruebas nuevas de interfaz compiladas con el frontend Dart.
  Esto no equivale a ejecución nativa ni a recepción de un mensaje.
- Pierre confirmó seis pruebas aprobadas de acción explícita, permiso denegado, copia controlada,
  error sin filtración, recepción genérica y finalización tardía tras salir.
  Se ejecutaron con las ocho existentes de login/cierre (14 en total).
- La instancia Pixel_8 utiliza una imagen Google Play compatible con Messaging.
- Pierre reinició Flutter completamente, accedió como Administración, preparó el
  dispositivo y copió el FID. Desde Firebase Console añadió ese identificador como
  dispositivo de prueba y envió un mensaje genérico con la app en segundo plano.
  Confirmó su recepción en el emulador. El identificador concreto no se guarda en Git.
- La recepción real en primer plano sigue pendiente de comprobación manual; su
  presentación genérica está cubierta por las pruebas de interfaz. No se probó
  todavía el envío automático desde Django ni la vinculación del dispositivo con
  cuentas, tutelas o asignaciones.
- El terminal automático de Flutter falla al ejecutar su subproceso Git; se
  resolvieron los paquetes con el ejecutable Dart y `FLUTTER_ROOT`. La comprobación
  nativa se realiza en el terminal habitual de Pierre.

Tras aprobar pruebas, reiniciar `flutter run` completamente para incorporar los
plugins Android; un hot reload/hot restart no instala las bibliotecas nativas.
Desde Administración abrir la prueba, autorizar notificaciones y obtener el FID.
Enviar un mensaje genérico de prueba desde Firebase Console a ese identificador,
comprobando recepción en el emulador. No requiere generar una APK de distribución.

## Siguiente incremento

La prueba no vincula dispositivos con cuentas ni implementa entrega automática de
avisos. El siguiente bloque móvil deberá integrar el protocolo preparado en
`FIREBASE_DEVICES.md`, controlar renovación y cierre/cambio de cuenta y comprobar
el desafío real a través de Render. Después se incorporarán destinatarios con
tutela/asignación vigente y envío que conserve el aviso aunque Firebase falle.
Las credenciales de envío pertenecen exclusivamente al backend en Render.
No se declarará completada HU06 por obtener un FID o recibir un mensaje aislado
desde la consola.
