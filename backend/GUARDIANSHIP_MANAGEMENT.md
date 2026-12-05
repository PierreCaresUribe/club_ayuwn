# HU03 — Apoderados adicionales y facultades independientes

Incremento del prototipo, 4 de diciembre de 2026. Completa un flujo que antes
existía parcialmente: el modelo y los controles de acceso admitían vínculos
`secondary`, pero el alta pública y Flutter solo gestionaban al principal.
Esta implementación no constituye una aprobación institucional del club.

## Comportamiento

- Administración abre **Personas → Alumnas → ficha → Apoderados y facultades**.
  La pantalla se titula **Apoderados y facultades**.
- Una alumna conserva un apoderado principal y puede tener otros apoderados
  autorizados. Deben existir como cuentas activas de apoderado; no se duplican
  cuentas ni se comparten credenciales.
- Para vincular un adicional, Administración confirma que verificó identidad y
  autorización. Esa declaración queda en la auditoría; la aplicación no realiza
  por sí sola la verificación documental o legal.
- Consultar ficha, avisar ausencias y realizar pagos se habilitan por separado
  para cada vínculo. Los adicionales comienzan sin facultades, salvo las
  seleccionadas expresamente. Ser principal tampoco sustituye las facultades.
- No se vincula de nuevo a la misma persona mientras tenga un vínculo vigente
  o programado con esa alumna. Debe existir matrícula y principal vigentes; se
  comprueba que el principal mostrado no haya sido reemplazado entretanto.
- Al revocar un adicional se conservan su cuenta, las demás alumnas vinculadas,
  los pagos existentes y la auditoría. Los permisos se vuelven a comprobar en
  cada solicitud, incluso con el mismo JWT.
- El principal se reemplaza mediante el flujo existente; no puede revocarse
  directamente dejando a la alumna sin principal. Cambiar el principal no
  concede facultades nuevas a los adicionales.
- Revincular a alguien crea otro período y no restaura automáticamente sus
  facultades anteriores. El retiro y reingreso conservan sus reglas existentes.

## API y concurrencia

Se reutilizan rutas existentes; no hay cambios de esquema ni migraciones nuevas.

- `GET /api/alumnas/{id}/tutela-principal/`: mantiene `guardianship` y
  `guardians`; añade `secondary_guardianships` y los últimos 50 movimientos en
  `history`. Solo Administración puede consultar este listado y su auditoría.
- `POST /api/tutelas/`: acepta `kind: secondary`, `expected_primary_id` y
  `authorization_confirmed: true`, además de las facultades explícitas.
- `PATCH /api/tutelas/{id}/`: el cliente envía `expected_revision`. Es
  obligatoria para adicionales; una versión antigua devuelve 409 sin modificar
  permisos. Para principal se conserva compatibilidad con clientes anteriores,
  aunque la pantalla actual también envía y comprueba la revisión.
- `POST /api/tutelas/{id}/revocar/`: revocación idempotente, solo adicionales.

Las mutaciones bloquean primero la alumna, como retiro y reemplazo de principal.
Esto serializa altas simultáneas y evita duplicar el vínculo o su auditoría.
La revisión procede del último evento de auditoría del vínculo. El historial
muestra cambios anteriores/nuevos de facultades, fecha y Administración; la
identidad concreta del responsable se conserva en la base de datos.

Los dos apoderados siguen sujetos al bloqueo financiero existente: uno no puede
crear otra orden Flow para un cobro con una operación pendiente del otro ni
obtener su enlace privado de pago. El cambio no amplía la autorización bancaria.

## Verificación ejecutada

- 134 pruebas de backend aprobadas, sin omisiones: gestión de tutelas, matriz de
  cuatro roles, retiro, reingreso, avisos de ausencia, estado de cobros y Flow.
  Incluyen 11 pruebas nuevas de este flujo, con alta concurrente, facultades
  independientes, conflicto de revisión y revocación con el mismo JWT.
- 14 pruebas Flutter aprobadas: 9 nuevas de tutelas y 5 de contacto existentes.
  Ejecutadas con el motor Flutter instalado y `test_api`, sin modificar sus
  declaraciones; la CLI ordinaria está limitada por permisos locales de procesos.
- Compilación web con el compilador oficial de Dart, configuración de API Render
  y CSP. Esto no equivale a verificar un despliegue ni un APK de publicación.
- Backend ejecutado contra PostgreSQL local desechable con datos sintéticos;
  no se usó la base productiva, cuentas reales ni operaciones de dinero.

Evidencia: `club/tests_guardianship_management.py`, `club/tests_role_matrix.py`,
`club/tests_student_withdrawal.py`, `club/tests_student_reentry.py`,
`club/tests_absence_notices.py`, `club/tests_guardian_statement.py`,
`club/tests_flow_payments.py` y `../mobile/test/guardianship_page_test.dart`.
Los resultados detallados se conservaron en el entorno de trabajo del desarrollo;
no representan una medición de SLA o una auditoría externa.

## Comprobación manual después de desplegar API y web

1. Con Administración, abrir la gestión de tutela de una alumna con matrícula
   y principal vigentes. Pulsar **Vincular otro apoderado**, elegir otra cuenta
   activa, habilitar solo **Consultar ficha**, confirmar autorización y guardar.
2. Con esa segunda cuenta, comprobar que puede consultar la alumna y que no
   puede justificar ausencias ni pagar por ella. Las facultades sobre otras
   alumnas no cambian.
3. Con Administración, modificar solo **Avisar ausencias** para ese vínculo y
   guardar. Con la segunda cuenta comprobar la nueva facultad sin volver a
   crear la cuenta. Consultar el historial de tutelas con Administración.
4. Con Administración, revocar el vínculo. Con la segunda cuenta ya abierta,
   actualizar o volver a consultar: ya no obtiene la ficha de esa alumna.
   La cuenta y el acceso que tenga sobre otras alumnas se conservan.
5. Confirmar que el principal mantiene sus facultades y que el historial incluye
   creación, cambios y revocación. Cancelar un diálogo no debe enviar cambios.

Pendiente: esta comprobación manual en los despliegues y dispositivos del usuario.
No se generó APK ni se actualizó el ZIP de entrega con este incremento.
