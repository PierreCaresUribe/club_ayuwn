# Registro de accesos denegados

Se registran las respuestas finales 401 (sin autenticación válida), 403 (prohibido),
404 de rutas API resueltas (recurso no disponible, sin afirmar si existe) y 429
(límite de intentos). También se registran esas respuestas en rutas de Django Admin.
Se excluyen rutas inexistentes, archivos estáticos y comprobaciones de salud.

Cada evento conserva UUID, fecha del servidor, estado HTTP, método, nombre y
plantilla de la ruta, identificadores numéricos/UUID intentados y, únicamente si
fue autenticado, el usuario responsable. Una firma inválida, sesión vencida o
revocada no se atribuye al usuario indicado en el token. No se registran cuerpos,
consultas, cabeceras, cookies, IP, contraseñas, códigos, tokens ni mensajes de error.
Los accesos válidos y las operaciones realizadas conservan sus auditorías propias.

El middleware escribe después de la operación, fuera de sus transacciones, para
que una operación rechazada y revertida no borre la evidencia. Referencia:
[transacciones de Django](https://docs.djangoproject.com/en/5.2/topics/db/transactions/).
La tabla es de solo inserción y lectura para el usuario operativo de PostgreSQL,
mediante la política existente de `config.audit_permissions`. El propietario de
la base conserva sus facultades administrativas; no se promete inmutabilidad frente a él.

Consulta: Django Admin → Accounts → Accesos denegados. Solo cuentas activas del
rol Administración con acceso al panel pueden consultar. No hay altas, cambios,
borrados ni acciones masivas desde el panel; no se añade una pantalla Flutter.

Si PostgreSQL no permite registrar el evento, se conserva la denegación original
y se emite `access_denial_audit_unavailable`, con UUID y estado, sin excepción ni
datos de la solicitud. Esto es una limitación explícita: no se garantiza una fila
en la base durante una indisponibilidad. No hay un sistema externo de alertas
configurado ni una política de retención aprobada. Se debe vigilar crecimiento y
definir retención antes de producción; no se introduce borrado automático.

Despliegue: aplicar `accounts.0014_accessdenialevent` y la política de permisos
del arranque existente de Render. La auditoría no modifica las reglas de acceso,
los pagos ni los informes académicos. Las pruebas usan datos ficticios y PostgreSQL
temporal; las pruebas y la comprobación manual de Render se documentan por separado.
