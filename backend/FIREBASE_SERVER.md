# Firebase servidor — transporte preparado

Estado al 25/11/2026: cliente privado de envío preparado, sin conectarlo todavía
a la publicación de avisos. El incremento posterior de registro de dispositivos
del backend está descrito en `FIREBASE_DEVICES.md`; su interfaz y registro manual
real están verificados. El flujo automático posterior tiene 42 pruebas nativas
aprobadas y vinculación real en Android confirmada con el permiso ya concedido.
El bloque inicial del transporte no modificó modelos, datos, endpoints ni Flutter.

## Credencial y configuración

Cuenta dedicada `club-ayuwn-fcm` del proyecto `club-ayuwn-demo`, con el rol
`roles/firebasecloudmessaging.admin`, configurada por Pierre. La clave privada
se conserva fuera del repositorio; Pierre confirmó su carga como Secret File
en Render, con nombre `firebase-service-account.json`. Su disponibilidad en
el proceso remoto todavía requiere despliegue y verificación.

Variables de entorno que utilizará el backend:

```text
FIREBASE_PROJECT_ID=club-ayuwn-demo
GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-service-account.json
```

La clave del servidor nunca se añade a Flutter, al JSON cliente Android o a Git.
El cliente valida identidad, proyecto y endpoint OAuth; no acepta credenciales
de otro tipo ni URLs de autenticación arbitrarias. La carga es explícita y
diferida: una credencial ausente no bloquea el arranque, login o avisos de Django.

Se usa `google-auth==2.63.1` para la firma RSA y credenciales OAuth con el único
scope `https://www.googleapis.com/auth/firebase.messaging`. Dependencias fijadas:
`cryptography==50.0.2`, `pyasn1==0.6.5`, `pyasn1-modules==0.4.2`. Instalación local
de ruedas compatibles y SHA-256 contrastados con PyPI; `pip check` correcto.
El instalador habitual no pudo reabrir sus temporales en este entorno de Windows;
se utilizó el instalador de ruedas de pip sobre las descargas verificadas.

## Transporte y diagnóstico

`club.firebase_client.FirebaseClient` realiza POST exclusivamente al endpoint
OAuth de Google y al endpoint FCM v1 del proyecto validado. TLS con CA de certifi,
verificación del certificado y nombre, sin seguir redirecciones, cuerpo máximo
de 16 KiB y timeout de diez segundos por petición. Caché de token por instancia
con exclusión mutua. No hay reintento automático de envío tras un resultado incierto.
Una operación con renovación OAuth puede requerir dos peticiones consecutivas.

`send_notice_signal(fid)` es transporte interno sin ningún endpoint público ni
llamador de negocio en este bloque. Solo admite un FID y texto fijo:
«Club Ayüwn / Tienes un aviso para consultar.». No admite contenido de la ficha,
títulos de avisos, pagos, datos médicos, nombres o tokens Django. Android usa
visibilidad privada y una vigencia de cinco minutos. La aceptación de FCM no
equivale a entrega o lectura; se devuelve únicamente aceptación/validación.

`validate_destination(fid)` utiliza `validate_only=true`, sin entregar el mensaje.
Los errores conservan códigos locales, sin el cuerpo del proveedor, clave, FID
o token OAuth. Solo un error FCM `UNREGISTERED` explícito se interpreta como
destinatario no registrado; un 404 genérico no se considera prueba suficiente.

El comando siguiente usa las variables del proceso, no accede a PostgreSQL y
comprueba únicamente el intercambio OAuth, sin enviar notificaciones:

```text
python -B backend/manage.py check_firebase_credentials
```

Resultado real observado con la credencial descargada en el PC:

```json
{"authenticated": true, "message_sent": false}
```

Esto acredita autenticación OAuth; no acredita por sí solo el permiso de envío,
la disponibilidad del Secret File en Render ni la recepción en un dispositivo.
Posteriormente se confirmó el desafío real Render → FCM → Android → confirmación
en Django, tanto manual como automático. Esa evidencia adicional se documenta en
`FIREBASE_DEVICES.md`; no convierte un simple chequeo OAuth en prueba de entrega.
La prueba real previa desde Firebase Console a Android sigue documentada en
`FIREBASE_ANDROID.md` y es una evidencia independiente.

## Verificación y continuación

Dieciséis pruebas `SimpleTestCase` aprobadas sin base de datos: firma y scope,
endpoint fijo, mensajes genéricos, validación sin entrega, caché/renovación,
errores, redirecciones, límites, TLS, privacidad y comando de diagnóstico.
Ejecución consolidada con siete pruebas de configuración Render: 23 aprobadas.
`manage.py check` y `pip check` correctos.

El backend de prueba de posesión y elegibilidad tras revocación se incorpora en
`FIREBASE_DEVICES.md`. Pendiente: destinatarios con permisos vigentes, cola durable
posterior al commit, reintentos controlados y cancelaciones.
No activar envío automático antes de completar esos controles y probarlos.
No se declara completada HU06.

Referencias oficiales:

- [Credenciales servidor y OAuth](https://firebase.google.com/docs/cloud-messaging/send/v1-api)
- [Destino FID de FCM v1](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages)
- [Validación sin entrega](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages/send)
- [Rol de mensajería](https://docs.cloud.google.com/iam/docs/roles-permissions/firebasecloudmessaging)
- [Secret Files de Render](https://render.com/docs/configure-environment-variables#secret-files)
