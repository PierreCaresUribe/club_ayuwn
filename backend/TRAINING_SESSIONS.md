# Entrenamientos — bloque de creación, consulta y cancelación

Decisiones del prototipo aprobadas por Pierre el 21 de noviembre de 2026, sin
atribuirlas como confirmaciones expresas del club y sin modificar informes 1/2:

- **DEC-ENT-01:** Súper Admin gestiona cualquier grupo. Docentes crean, consultan
  y cancelan solo en grupos con asignación vigente. Apoderados consultan clases
  de alumnas autorizadas y no crean ni cancelan.
- **DEC-ENT-02 / RC01 resuelto:** la matrícula debe estar habilitada y la alumna
  pertenecer al grupo en el instante de inicio programado de la clase. Un
  traslado o retiro posterior no cambia esa elegibilidad; una incorporación
  posterior no la concede. La docente debe conservar autorización vigente al
  registrar o corregir, independientemente de la elegibilidad histórica.
- **DEC-ENT-03:** cambios conservan fecha efectiva, fecha de registro y actor.
  La fecha declarada de un entrenamiento no es la fecha de creación del registro.

Corrección indicada por Pierre: en `REQUISITOS4`, **VP03 corresponde a
recuperación de acceso**; el caso de cambios de matrícula durante una clase es
**RC01**. Las referencias anteriores del proyecto que usaban VP03 para ese caso
no deben trasladarse a informes nuevos. El tratamiento de recuperación de
acceso de HU01 conserva sus propios pendientes.

## API y autorización

`GET/POST /api/entrenamientos/`, `GET /api/entrenamientos/<uuid>/` y
`POST /api/entrenamientos/<uuid>/cancelar/` validan sesión, cuenta, rol y alcance
en Django. Listado paginado de veinte, filtro por día y grupo; no se siguen URL
externas de paginación. Respuestas `no-store`. Los nombres administrativos
públicos se muestran como «Administración»; la auditoría conserva el actor real.

La fecha por defecto viene del servidor. Las horas declaradas se interpretan
en la zona del club, reutilizando la validación de horas ambiguas/inexistentes.
Se exige término posterior al inicio y se rechazan dos sesiones programadas
con el mismo grupo e intervalo. No se inventa una prohibición general de
solapamientos distintos. El formulario móvil registra un día con inicio y
término, sin generar recurrencias.

No se ofrece edición ni eliminación de entrenamientos: sus horarios programados
permanecen estables para interpretar RC01. Una cancelación conserva el registro.
Los reintentos usan UUID y recibo con HMAC; repetir un envío exacto no duplica
clase, cancelación, auditoría ni aviso. Cambiar el contenido devuelve conflicto.
Los permisos se comprueban de nuevo incluso al repetir una solicitud.

## Elegibilidad y cancelación

La elegibilidad cruza intervalos de grupo y matrícula con el último estado de
matrícula efectivo hasta el inicio de la clase. Los límites son `[inicio, fin)`.
No utiliza el grupo actual como sustituto del histórico ni interpreta falta de
historia como una ausencia. Las fechas anteriores a la inicialización de los
intervalos no se reconstruyen.

La cancelación exige motivo y revisión vigente. Bloquea la fila de clase,
revalida la docente y rechaza asistencia ya confirmada. Guarda estado cancelado,
responsable, fechas, auditoría y **un aviso urgente persistente** en una misma
transacción. No crea recuperación ni marcas de asistencia automáticamente.

Los destinatarios de cancelación son una instantánea de las tutelas con consulta
vigente de alumnas elegibles al inicio programado, calculada al cancelar. Para
leer el aviso se vuelve a exigir el vínculo actual autorizado con esa alumna.
Un apoderado que solo comparte el grupo, sin ser destinatario, no obtiene ese
aviso. La revocación del vínculo impide nuevas lecturas. Se mantienen las reglas
de retiro de avisos ya existentes: repetir la cancelación no republica un aviso
retirado ni elimina su trazabilidad.

La bandeja y el detalle identifican el aviso como «Urgente». **FCM/push sigue
pendiente**; este incremento no afirma entrega al teléfono ni lectura del aviso.

## Verificación y límites

Pasaron 63 pruebas enfocadas, incluidas 17 nuevas de entrenamientos. Cubren
permisos de colección/objeto, alcance tras revocación, hora/autor del servidor,
RC01 en traslados/retiros e incorporación posterior, unicidad, reintentos,
rollback, destinatarios, cancelaciones simultáneas y el bloqueo compartido con
el futuro escritor de asistencia. Se usó PostgreSQL temporal y la base local
de la app quedó intacta.

`club.0014_training_sessions` pasó el ensayo en una rama temporal de Neon:
conservó nueve fichas, datos de contacto, matrículas, tutelas, períodos de grupo,
categorías, confirmaciones y tres avisos. Las tablas nuevas empezaron vacías.
Se comprobaron las escrituras del rol operativo y restricciones, con rollback
de los datos de prueba; producción quedó igual durante el ensayo.

La app y la suite de 54 pruebas de widget compilan. Pierre ejecutó la suite
nativa e informó «54 all tests passed». No se generó APK.

Tras desplegar `b3c57f2`, la comprobación SQL de solo lectura confirmó la
migración, privilegios operativos y conservación de las nueve alumnas y sus
relaciones. El endpoint HTTPS de salud respondió correctamente. Pierre confirmó
los cuatro pasos manuales: creación y cancelación por `admin_demo`, consulta de
la clase cancelada y aviso urgente firmado «Administración» por `camila.solis`,
sin controles de creación/cancelación para la apoderada. Esta evidencia manual
no incluye una nueva comprobación móvil con docente ni un registro de asistencia.

**Asistencia todavía no tiene endpoints de registro o corrección.** Se preparó
el indicador interno `attendance_confirmed_at` y el bloqueo de clase que deberá
usar ese escritor. La prueba de concurrencia verifica ese protocolo con una
confirmación interna controlada, no un flujo móvil de asistencia ya implementado.
El próximo bloque deberá integrar lista completa, omisiones, ventanas y marcas
reales con este mismo control antes de declarar cerrada HU04.
