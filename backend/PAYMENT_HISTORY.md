# HU09 — Historial y detalle de pagos

Incremento de consulta, sin migraciones ni escrituras financieras. Desde
Mensualidades/Mis cobros se accede a **Historial de pagos**, con Flow Sandbox y
transferencias de prueba. Solo se incluyen abonos registrados; un intento de
Flow pendiente, incierto, rechazado o excedente sin imputación no se presenta
como otro pago de la deuda. No se generan comprobantes tributarios ni PDF.

## Alcance y permisos

- `GET /api/pagos/historial/`: listado de veinte registros por página.
- `GET /api/pagos/historial/flow|transfer/<uuid>/`: detalle revalidado.

Súper Admin consulta todos los abonos. Apoderados solo consultan alumnas con
tutela y facultad `can_pay` vigentes, incluso para pagos antiguos. Revocar esa
facultad retira lista y detalle aunque el JWT siga válido. Una docente recibe
403; una sesión inválida, 401; un UUID fuera del alcance de un apoderado, 404.
No existen métodos de modificación en estos endpoints.

El detalle presenta alumna, concepto, período, mes del cobro, importe, medio y
momento de registro del servidor. Para una transferencia también distingue
la fecha de recepción declarada por Administración. La referencia bancaria
privada solo aparece en el detalle de Súper Admin, nunca en listas o respuestas
para apoderados. No se publica el nombre de acceso `admin_demo`.

No se cargan órdenes Flow mediante joins: el historial no requiere tokens,
enlaces de checkout ni correo del pagador. Selecciona únicamente campos de
presentación y no llama al proveedor ni verifica/crea pagos al consultar.

## Filtros e interfaz

Filtros `search`, `student_id`, `month` y `page`, todos validados. `month` es el
**mes de registro del abono**, según America/Santiago; no es el mes cobrado ni
la fecha de recepción bancaria. La interfaz lo indica expresamente y toma el
mes inicial del servidor. Orden descendente por registro e ID, con desempate
estable y paginación de veinte.

Flutter construye sus propias solicitudes de página; no sigue URLs arbitrarias
del campo `next`. Reconsulta cada detalle antes de mostrarlo. Una denegación o
un error no reutilizan información de la lista como detalle; un fallo del
servidor tampoco se presenta como historial vacío. La expiración se propaga
hasta el inicio de sesión y las pantallas liberan sus referencias en memoria.

## Evidencia

38 pruebas enfocadas de backend aprobadas: trece nuevas del historial, ocho
de consulta consolidada y diecisiete de transferencias. Se verificaron permisos,
revocación, UUID ajenos, privacidad, mes de registro en zona del club, filtros,
paginación, ausencia de escrituras/llamadas a Flow y serialización sin N+1.
PostgreSQL temporal independiente; base local intacta y sin omisiones.

Compilación Dart de la aplicación y de ocho pruebas nuevas de interfaz correcta.
Pierre confirmó 19 pruebas nativas de Flutter aprobadas: historial y mensualidades.
El código está desplegado en Render y utiliza el esquema `0023` ya aplicado.
Pierre confirmó los dos registros de Administración y el historial limitado a
Martina para Camila, incluida la consulta del detalle. Las comprobaciones
autenticadas de la API verificaron ambos medios, referencia bancaria solo para
Administración y 404 al solicitar un pago fuera del alcance de Camila. Se
revocaron las sesiones temporales y no se enviaron escrituras financieras.
Los informes 1 y 2 y las decisiones pendientes de conciliación no se modifican.
