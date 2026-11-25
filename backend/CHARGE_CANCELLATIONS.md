# Anulación de cobros — HU09

Decisión aprobada por Pierre para el MVP el 24/11/2026, sin atribuirla como
política institucional definitiva. Implementación desplegada, pruebas nativas
de Flutter aprobadas y comprobación manual remota confirmada por Pierre.

## Regla

Solo un Súper Admin activo anula una mensualidad o un cobro extraordinario.
Debe indicar un motivo de hasta 300 caracteres. El estado mostrado es **Anulada**
(`status=cancelled` en la API). Se conservan emisión, importe, vencimiento, concepto
y período originales. Una anulación no devuelve dinero ni cancela una transferencia.

`ChargeCancellation` es un recibo separado: cobro, motivo, responsable tomado de
sesión, fecha del servidor y UUID de solicitud. Solo admite un cobro y una anulación
por cobro. Repetir el mismo UUID y cuerpo devuelve el mismo recibo; reutilizarlo
con otros datos o intentar otra anulación genera conflicto. El rol operativo de
Render puede insertar y consultar la evidencia, pero no actualizarla ni borrarla.

No se anula si existe un abono confirmado o una orden Flow en creación, incierta,
pendiente, en revisión, pagada o excedente. Un vencimiento local no prueba cierre.
Si todas las órdenes terminaron sin pago, se reconsulta Flow antes de anular.
El rechazo de creación por correo, sin orden del proveedor, conserva su evidencia
explícita y no se transforma en una orden o un pago ficticio.

Si Flow no responde, no se anula: un antiguo cierre sin pago pasa a revisión y
no autoriza tampoco una transferencia nueva. Si Flow vuelve a indicar pendiente,
ese estado reemplaza al antiguo cierre y bloquea la anulación. Un pago válido
detectado durante la comprobación conserva su abono y bloquea la operación.
Los eventos de verificación se conservan incluso si se deniega la anulación.

El bloqueo financiero existente serializa anulación, transferencia, reserva Flow
y aplicación de pagos. La llamada de red se realiza fuera de transacciones.
Antes de insertar se revalida el rol, el cobro, los abonos, todas las órdenes y sus
últimos eventos; un cambio concurrente obliga a revisar de nuevo.

Un pago real confirmado excepcionalmente después de la anulación se conserva
como `excess`, sin imputarlo al cobro anulado, reabrir deuda, devolver dinero o
reasignarlo automáticamente. Su resolución continúa pendiente de RC03.

## API e interfaz

`POST /api/cobros/monthly|extraordinary/<uuid>/anular/` acepta exclusivamente
`request_id` y `reason`. No acepta responsable, importe o fechas aportados por
Flutter. Las sesiones normales de apoderado/docente no autorizan esta operación.

Administración ve el botón, la confirmación con motivo y, después, el recibo con
fecha y «Administración». Una respuesta incierta conserva UUID/cuerpo para
reintentar. La interfaz no anuncia éxito sin un recibo válido del servidor.

El apoderado conserva el concepto visible como anulado y sin botón de pago.
No recibe el motivo privado de administración. Los totales pendientes, vencidos
y programados excluyen anulaciones. Se bloquean pagos Flow y transferencias
también en servidor, aunque se manipule la interfaz o se use una pantalla antigua.

La unicidad alumna/período y concepto/período no se elimina: una tarea mensual
no vuelve a emitir automáticamente un cobro anulado. No se implementa una
sustitución, edición de importe ni reversión de la anulación en este bloque.

## Verificación y despliegue

170 pruebas enfocadas aprobadas, sin omisiones, en PostgreSQL temporal separado:
autorización, recibos, auditoría,
Flow incierto, cierre sin pago, confirmación tardía, totales, rollback, revocación
del rol durante HTTP y carreras reales entre dos conexiones. Base local intacta.
La compilación Dart no sustituye la ejecución nativa de las pruebas Flutter.

Aplicación y siete pruebas nuevas de Flutter compiladas correctamente. Pierre
confirmó las 28 pruebas nativas aprobadas en Windows: siete de anulación,
once de mensualidades y diez de extraordinarios.
Migración `0025_charge_cancellations` aprobada en la rama temporal
`br-silent-credit-bdc09kpl`: filas existentes, nueve alumnas y dos abonos conservados;
restricciones e inserción con rol operativo verificadas y revertidas. UPDATE/DELETE
de la evidencia de anulación denegados. Huellas de producción intactas;
migración productiva aplicada en el despliegue posterior.

El arranque de Render aplica `0025_charge_cancellations` y los permisos de
solo inserción/consulta sobre la nueva tabla. No requiere secretos ni variables
adicionales. Informes académicos 1 y 2 intactos; no se genera APK.

Pierre creó «Materiales — prueba de anulación» para Emilia Rojas Solís por
$1.000 CLP y confirmó su anulación con motivo. Administración conserva estado,
motivo, fecha y responsable; no ofrece registrar transferencia. Desde Camila
Solís confirmó estado Anulada, ausencia del botón de pago, exclusión de los
$1.000 del pendiente y ocultación del motivo administrativo. No se realizó un pago.
La consulta autenticada inicial también verificó los dos conceptos pagados sin
facultad de anulación; la consulta posterior verificó un anulado visible a
Administración y Camila, sin botón de pago ni motivo privado para ella.
El bloqueo con Flow pendiente se probó en aislamiento;
no se presenta como un ensayo manual remoto realizado.

Comprobación manual posterior al despliegue:

1. Registrar un extraordinario ficticio de prueba y anularlo con motivo.
2. Verificar estado, motivo y fecha conservados al actualizar Administración.
3. Consultarlo como apoderado autorizado: anulado, sin pago y fuera del pendiente.
4. Comprobar que un cobro pagado no ofrece anulación ni admite la solicitud.
5. Una orden Flow pendiente requiere comprobar su estado; no basta su vencimiento.
