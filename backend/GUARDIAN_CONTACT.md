# Contacto e identidad de cuentas adultas — decisión del MVP

Actualización solicitada por Pierre el 27 de noviembre de 2026: apoderados y
docentes tienen los mismos campos de registro: nombres, apellidos y celular
obligatorios; domicilio y RUN opcionales. No se pide celular propio a menores.
Es una decisión del prototipo, no una aprobación institucional ni una corrección
de los informes académicos 1/2.

- `User.contact_phone` conserva el número canónico internacional. PostgreSQL
  admite ese número solo en cuentas docentes o de apoderados. Las cuentas
  anteriores sin celular siguen funcionando y Administración puede completarlas.
- `User.contact_address` es opcional; `User.run` admite NULL. Django normaliza
  y valida formato/DV del RUN. La base exige formato canónico y evita repetir RUN
  dentro del mismo rol. Una persona puede conservar cuentas separadas de docente
  y apoderado con el mismo RUN, conforme al diseño de roles vigente.
- `GET/POST /api/accounts/<id>/contacto/` exige Administración activa y destinatario
  docente o apoderado. Las respuestas usan `no-store`. Las listas generales y
  usuarios sin ese permiso no reciben domicilio, RUN ni celular.
- Guardar bloquea actor y cuenta, exige revisión vigente y UUID de solicitud.
  Repetir el mismo envío no vuelve a modificar; otro contenido con esa UUID o
  una versión anterior recibe HTTP 409. El formulario permite corregir un RUN
  rechazado con HTTP 400; no deja los datos bloqueados para siempre.
- La auditoría registra responsable, destinatario, fecha del servidor, revisión
  y HMAC, sin copiar valores privados en claro. Los recibos nuevos cubren celular,
  domicilio y RUN; los antiguos conservan su huella de celular. Esto no cifra los
  datos de la cuenta ni permite reconstruir los valores anteriores.
- `accounts.0012` añade campos y modifica restricciones sin borrar cuentas.
  La tabla de auditoría sigue protegida contra UPDATE/DELETE/TRUNCATE del rol
  operativo; las migraciones utilizan la conexión del propietario.

## Verificación

119 pruebas de backend aprobadas en PostgreSQL temporal separado de la aplicación;
guardado/reintento también comprobados con el rol operativo restringido y tres
intentos reales de modificar o borrar la auditoría rechazados. 35 pruebas Flutter
aprobadas usando el motor instalado, incluyendo ambos registros, identidad,
direcciones, reintentos, conflictos, edición, grupo y reingreso. Análisis Dart de
diez archivos sin errores ni advertencias. Compilación web completada.
Esto no constituye todavía verificación manual del cambio desplegado en Render
ni verifica titularidad de números, domicilios o RUN mediante un registro oficial.

Evidencia: `accounts/tests_guardian_contact.py`, `accounts/tests_pending_registration.py`,
`club/tests_student_addresses.py`, `club/tests_student_identity.py`,
`mobile/test/account_address_test.dart`, `mobile/test/guardian_contact_test.dart`.
