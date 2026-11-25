# Recuperación de acceso — HU01

Estado al 25/11/2026: implementado, desplegado en Render y verificado en aislamiento,
con 18 pruebas nativas Flutter aprobadas y comprobación manual remota confirmada.
Decisión aprobada por Pierre para el MVP; el procedimiento institucional concreto
de identificación aún debe validarse con el club. Informes 1 y 2 intactos.

## Procedimiento

1. Súper Admin verifica la identidad por un procedimiento autorizado fuera de
   la aplicación. Conocer el RUN no basta ni existe un endpoint que lo acepte
   como prueba. Antes de emitir debe confirmar expresamente esa verificación.
2. En «Cuentas y acceso», selecciona la persona y «Recuperar acceso». Se muestra
   un código aleatorio de un uso, válido por treinta minutos, con cinco intentos
   fallidos como máximo. El usuario activo conserva su contraseña y sesiones
   actuales hasta completar correctamente el cambio.
3. La persona abre «Recuperar acceso» desde el inicio de sesión, introduce su
   usuario y código, y escribe dos veces su nueva contraseña. Se aplican los
   validadores existentes (15–72 caracteres, contraseñas comunes, similitud con
   datos personales y fortaleza); no se crea automáticamente una sesión.
4. Contraseña, consumo del código, revocación de todas las sesiones API anteriores
   y auditoría se confirman en una transacción. La persona inicia sesión con la
   contraseña nueva. Se restablecen únicamente sus contadores de bloqueo de login;
   no se eliminan historiales de acceso ni se desbloquean otras cuentas.

La verificación externa es una responsabilidad humana: la casilla registra la
atestación del administrador, no demuestra por sí sola que el procedimiento se
realizó. No se almacenan RUN, fotos, documentos o respuestas de identificación.

## Controles

- `PasswordRecovery` conserva únicamente el hash Argon2id del código y estado
  operativo. Restricciones de PostgreSQL: una emisión no cerrada por cuenta,
  máximo cinco fallos, duración máxima de treinta minutos y estados de consumo/
  revocación coherentes. El código nunca aparece en la auditoría ni en el `repr`
  del resultado de emisión.
- `RecoveryEvent` registra emisión, revocación, fallo, agotamiento, caducidad,
  rechazo de contraseña y finalización, con fecha del servidor. Las operaciones
  administrativas llevan actor; un intento público fallido no se atribuye
  falsamente a una persona autenticada. El rol operativo de Render puede insertar
  y consultar esta bitácora, pero no actualizarla ni borrarla.
- El código claro se devuelve exclusivamente en la creación. Repetir el UUID de
  solicitud devuelve metadatos, sin recuperar el secreto ni renovar su caducidad.
  Emitir otro requiere una acción explícita y revoca el código anterior. Ante una
  respuesta perdida, la interfaz conserva el UUID para el reintento.
- Usuario desconocido, código erróneo, agotado, usado, caducado o cuenta no apta
  tienen el mismo rechazo público. Se realiza trabajo de hash comparable; no se
  afirma igualdad exacta de tiempos de red. Errores de contraseña solo se muestran
  después de validar el código.
- Diez solicitudes públicas por IP en quince minutos, mediante contadores
  transaccionales y HMAC de la IP, con un propósito independiente de activación.
  Las fechas vienen del servidor y la dirección usa el resolutor de proxy existente.
  Los cinco fallos invalidan el código, no bloquean la cuenta ni su login habitual.
- Cuentas desactivadas, sin contraseña utilizable o sin rol válido no se activan
  mediante este flujo. Desactivar el acceso revoca sus códigos pendientes. Primera
  activación y recuperación tienen registros y rutas independientes.
- Login API bloquea la fila de usuario antes de comprobar credenciales y crear
  sesión. Así, un login con la contraseña antigua que empezó antes del cambio
  termina revocado; uno posterior no autentica la contraseña anterior. El cambio
  invalida también sesiones Django mediante el hash de autenticación. Esto no
  pretende interrumpir retroactivamente operaciones ya autorizadas en curso.
- Solo cambia el hash de contraseña: conserva nombre, rol, flags, tutelas,
  asignaciones e historial. La pestaña «Administración» permite ver cuentas
  administrativas existentes; no crea Súper Admin adicionales. Si no queda ningún
  administrador con acceso, la recuperación requiere intervención operativa fuera
  de la app, con comprobación de identidad; no hay autoelevación pública.
- Respuestas `no-store`/`no-cache`, cuerpos sensibles protegidos en los reportes de
  errores y sin contraseñas/códigos en URLs. Flutter conserva los secretos en memoria
  y limpia los campos al salir o completar. «Copiar código» solo usa el portapapeles
  por acción expresa; no se guarda un historial de códigos ni se envían por correo.

Estos controles siguen las recomendaciones de
[OWASP para recuperación de contraseñas](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)
sobre códigos aleatorios, consumo único, caducidad, limitación, contraseña validada,
login posterior y revocación. La notificación por correo posterior al cambio no
forma parte de este incremento: falta un canal institucional verificado.

## API

- `POST /api/accounts/<id>/recovery/`: Súper Admin activo; cuerpo estricto
  `request_id` y `identity_verified=true`. No acepta código, contraseña, RUN,
  responsable, plazo ni facultades desde el cliente. La emisión verifica de nuevo
  la autoridad en PostgreSQL, además de la autenticación inicial.
- `POST /api/auth/recover/`: público y limitado, recibe exclusivamente `username`,
  `code` y `new_password`. Devuelve `status=completed` al finalizar; nunca JWT.
- `GET /api/accounts/` incluye `can_issue_recovery` calculado por servidor.

## Evidencia y despliegue

109 pruebas enfocadas de backend aprobadas inicialmente: recuperación, login,
activación, contraseñas, limitación y alta pendiente. Después se ampliaron los
casos de separación de cuentas y sesión Django y se aprobaron las 22 pruebas
de recuperación. Sin omisiones; PostgreSQL temporal separado y base local intacta.
Se prueban rollback, consumo único, intentos simultáneos, reemisión idempotente,
caducidad durante el hash, contraseñas débiles, JWT anterior, rol conservado y
carrera entre login y recuperación. No se suman ambas ejecuciones como casos únicos.

Migración `accounts.0009_password_recovery` verificada en la rama temporal
`br-jolly-pine-bdhp9sjg`: filas existentes, contraseñas, roles, sesiones, nueve alumnas
y dos abonos conservados. Inserción/consumo y restricciones probados con el rol
operativo y revertidos; UPDATE/DELETE de auditoría denegados. Huellas de producción
intactas durante el ensayo aislado; migración productiva aplicada y consultada
posteriormente en solo lectura.

La aplicación Dart y las nuevas pruebas de interfaz compilan. Pierre confirmó
las 18 pruebas nativas aprobadas en Windows: diez casos nuevos y los ocho
existentes de login/cierre de sesión. Se corrigió la codificación de la respuesta
simulada de recuperación para representar JSON UTF-8. El arranque de Render aplica la migración y los permisos sobre
la nueva auditoría. No requiere secretos, paquetes ni variables nuevas ni una APK.

Pierre emitió el código para la cuenta ficticia Natalia Ferrada desde Administración,
completó la recuperación en Flutter y confirmó el login con su nueva contraseña y
el rechazo de la credencial anterior. La contraseña nueva solo la conoce Pierre;
la credencial antigua del archivo privado de datos de demostración quedó obsoleta.
La consulta remota de solo lectura confirmó emisión por `admin_demo`, código
consumido, exactamente un evento de finalización atribuido a Natalia, hashes
Argon2id, caducidad de treinta minutos y conservación del rol docente y acceso
activo. Las quince sesiones anteriores al cambio figuran revocadas; no se infiere
que todas estuvieran vigentes antes del cambio. No se solicitó ni almacenó su
contraseña nueva durante esta comprobación.

Los cinco intentos, caducidad, código ajeno/consumido, JWT anterior, sesión web y
carreras se verificaron en aislamiento; no se presentan como ensayos manuales
remotos adicionales. Este incremento no declara completada toda HU01.

Tras desplegar, comprobar con una cuenta ficticia activa: emisión tras verificación,
código incorrecto, contraseña fuerte, login nuevo, rechazo de contraseña anterior,
rechazo del JWT anterior y del código ya consumido. No cambiar la cuenta del único
Súper Admin durante la demostración ordinaria. Nunca compartir la nueva contraseña
por el chat ni introducir datos reales para ensayar la identificación.
