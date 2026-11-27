# Contacto del apoderado — decisión del MVP

Actualización solicitada por Pierre el 27 de noviembre de 2026. El celular se
registra en la cuenta del apoderado, sin solicitar un celular propio a menores.
No es una confirmación institucional ni una modificación de los informes 1/2.

- `User.contact_phone` conserva el número canónico internacional; la restricción
  de PostgreSQL impide números en cuentas de otro rol.
- El alta pendiente de apoderados exige celular. Las cuentas anteriores siguen
  funcionando aunque todavía no lo tengan. No se copian automáticamente los
  números anteriores de las fichas, porque no se conoce su titularidad.
- `GET/POST /api/accounts/<id>/contacto/` exige Administración activa y destinatario
  apoderado, con respuestas `no-store`. Las listas generales no incluyen celular.
- Guardar bloquea el actor y la cuenta; exige versión vigente y UUID de solicitud.
  El mismo envío no genera otra modificación; otro contenido con la misma UUID
  o una versión anterior recibe HTTP 409. Una denegación no actualiza datos.
- `AccountContactChange` conserva responsable, cuenta, fecha del servidor,
  revisión y HMAC de los valores y de la solicitud; no copia el número en claro.
  El HMAC no es cifrado del celular ni permite recuperar valores anteriores.
- La migración `accounts.0011_guardian_contact` no elimina datos. La tabla de
  auditoría se incluye en la política que quita UPDATE/DELETE/TRUNCATE al rol
  operativo de Render; las migraciones se ejecutan con el rol propietario.

## Verificación de este bloque

En PostgreSQL local desechable y separado: 108 pruebas de backend aprobadas;
guardado y reintento comprobados también con el rol operativo restringido;
UPDATE, DELETE y TRUNCATE del nuevo historial rechazados realmente.
En el motor Flutter instalado: 30 pruebas de interfaz aprobadas, incluyendo
calendario sin escritura, ausencia de campo celular en fichas, gestión de contacto,
reintentos, conflicto, alta, cambios de grupo y reingreso. Análisis Dart de diez
archivos sin errores ni advertencias. Esto no acredita todavía pruebas manuales
del cambio desplegado en Render ni titularidad real de los números.

Pruebas en el repositorio: `accounts/tests_guardian_contact.py`,
`accounts/tests_pending_registration.py`, `club/tests_student_identity.py`,
`mobile/test/guardian_contact_test.dart` y regresiones de las fichas.
