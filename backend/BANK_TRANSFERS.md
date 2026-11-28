# Transferencias históricas — solo consulta

## Regla vigente del MVP (27/11/2026)

Los nuevos pagos se inician desde la aplicación mediante Flow. Se retiró el
registro manual de transferencias tanto de Flutter como de Django. El antiguo
endpoint de alta devuelve HTTP 410 a Administración autenticada; no valida,
crea ni reproduce recibos, ni concede abonos. Mantiene los controles de sesión
y rol. No existe una variable para reactivarlo.

Se conservan las transferencias ya registradas, sus abonos y auditorías. Siguen
figurando pagadas en saldos e historial y bloquean pagar nuevamente la misma
deuda. El Súper Admin puede consultar su detalle, nunca editarlo ni borrarlo.
No se ejecutan migraciones, borrados ni reclasificaciones de pagos anteriores.

Esta regla limita el portal del club; no impide que alguien envíe dinero por
fuera a una cuenta bancaria, ni convierte un pago en cumplimiento tributario.

## Documentación histórica de la funcionalidad retirada

# HU09 — Transferencias verificadas por Administración

Decisión del tesista, 24/11/2026: solo transferencias bancarias; efectivo fuera
del MVP. El Súper Admin verifica el ingreso en los movimientos de la cuenta del
club. Un comprobante aportado por otra persona no constituye esa verificación.
El prototipo utiliza registros identificados como **transferencias de prueba**;
la aplicación no conecta con un banco ni comprueba automáticamente una cartola.
Los informes 1 y 2 no se modifican.

## Registro y consulta

Desde Mensualidades o Cobros extraordinarios, Administración puede registrar una
transferencia por el importe completo de un concepto exigible y ya emitido.
Recoge referencia, fecha de recepción y confirmación explícita de verificación.
Importe y concepto se contrastan con la deuda en Django; responsable y fecha de
registro proceden del servidor. La fecha del movimiento es un dato administrativo
distinto del momento de registro y no puede estar en el futuro.

El calendario se inicializa con la fecha de Santiago proporcionada por Django,
no con el reloj del emulador. No hay subida de comprobantes, efectivo, abonos,
pagos conjuntos, edición de deuda ni devoluciones en este incremento.

- `GET /api/cobros/monthly|extraordinary/<uuid>/transferencia/`: vista previa y día del servidor.
- `POST` al mismo destino: recibo UUID, importe, referencia, fecha y confirmación de verificación.
- `GET /api/pagos/transferencias/<uuid>/`: registro privado para Súper Admin.

La consulta muestra referencia, recepción, responsable público «Administración»
y hora de registro. El actor interno queda identificado en base de datos.
El apoderado con facultad de pago vigente ve el concepto pagado, su origen como
transferencia y el total pendiente actualizado. No recibe la referencia bancaria
ni los identificadores de auditoría. Docentes y apoderados no registran ni
consultan el detalle privado de transferencias, incluso manipulando UUID.

## Integridad y relación con Flow

`BankTransfer` conserva la declaración administrativa y `BankTransferEvent` su
auditoría. `PaymentCredit` exige exactamente una fuente: orden de Flow o
transferencia. Conserva la restricción de un único abono por concepto. Todo el
registro es atómico; si falla la auditoría se revierten transferencia y abono.

El recibo UUID permite reintentar el mismo envío después de perder la respuesta.
Cambiar sus datos genera conflicto. Referencia normalizada, día e importe no
pueden repetirse en otra asignación. Este criterio conservador del MVP no presume
que una referencia bancaria sea globalmente única: una colisión requiere revisión
administrativa, no cambiar datos para eludir el control.

El bloqueo financiero compartido serializa transferencias y reservas de Flow.
Un intento electrónico `creating`, `unknown`, `pending` o `review`, aunque haya
vencido localmente, bloquea la transferencia hasta conciliación. Un pago ya
registrado también la bloquea. Una confirmación real tardía de Flow posterior a
una transferencia queda como excedente; no sustituye el abono ni genera otro.
Registrar la transferencia nunca crea una orden electrónica ni llama a Flow.

El rol operativo de Render carece de UPDATE/DELETE sobre las transferencias,
sus eventos y los abonos. El propietario de migraciones es independiente.
No se implementa todavía la reversión/conciliación extraordinaria de RC03.
Los cobros anulados no admiten transferencias; véase
[CHARGE_CANCELLATIONS.md](CHARGE_CANCELLATIONS.md). Anular deuda no revierte dinero.

## Verificación y despliegue

137 pruebas de backend pasaron en PostgreSQL temporal separado de la base local,
incluyendo permisos, recibos, duplicados, rollback, visibilidad y carreras entre
transferencias y reservas de Flow. No hubo omisiones.

`0023_bank_transfers` se ensayó en la rama Neon temporal
`br-little-butterfly-bdwzeeen`, con caducidad 25/11/2026 23:22:15 UTC. Conservó
todas las columnas y filas anteriores, las nueve alumnas y el abono existente de
Flow. Las inserciones de prueba se revirtieron y se comprobaron restricciones y
denegaciones de modificación con el rol operativo. La base de demostración no
se modificó durante ese ensayo.

Se compiló Dart para la aplicación y las siete pruebas nuevas del diálogo.
Pierre confirmó 48 pruebas nativas de Flutter aprobadas: transferencias,
mensualidades, extraordinarios y Flow. Después del despliegue se verificaron
la migración aplicada, las restricciones de modificación del rol operativo y
la conservación del pago anterior de Flow.
No se generó una APK de distribución ni se registró una transferencia real.

Pierre registró y confirmó una transferencia ficticia de $11.000 CLP para
Antonia. Neon confirmó un único abono, un evento de auditoría, responsable
Súper Admin y fecha de servidor. La consulta autenticada del registro por
Administración devolvió los datos esperados. Una apoderada recibió 403 al
consultar ese detalle privado; su consulta financiera tampoco incluyó el cobro
de Antonia porque carece de facultad de pago para ella. El pago previo de Flow
siguió visible y pagado. Las sesiones de estas comprobaciones fueron revocadas.
La visibilidad positiva de una transferencia en el resumen de un apoderado con
facultad se verificó en las pruebas de backend; no se atribuye esa prueba manual
a una cuenta que carece del permiso. Efectivo, devoluciones y RC03 siguen fuera
de este incremento.
