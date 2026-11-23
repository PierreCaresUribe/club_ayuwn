# HU09 — Vista previa, emisión y consulta de mensualidades

## Decisiones aprobadas para el MVP

Pierre aprobó expresamente tres reglas de diseño: ingreso a mitad de mes
proporcional por días calendario, cinco días desde emisión efectiva tardía y
tarifa del nuevo grupo desde el mes siguiente a un traslado. La excepción
individual del mes mantiene prioridad. No son confirmaciones institucionales
definitivas y no se modifican los informes 1 y 2.

Este incremento implementa emisión **supervisada por Administración**, por
alumna/período, con vista previa y confirmación. No configura todavía un
programador periódico en Render, emisión masiva, recordatorios o Flow. El
servicio transaccional es la base para recuperar cuotas faltantes sin duplicar;
la ejecución programada se incorporará separadamente. No se mueve dinero.

## Cálculo y vencimiento

- Días incluidos: desde la fecha local de inicio de matrícula, inclusive,
  hasta el último día del mes. Matrícula previa al mes: mes completo.
- Fórmula: monto mensual seleccionado × días incluidos ÷ días del mes.
  `Decimal` y `ROUND_HALF_UP` redondean una sola vez al peso entero más cercano;
  medio peso sube. Se consideran meses de 28, 29, 30 y 31 días.
- Grupo: el vigente al inicio local del mes o, para un ingreso posterior, en
  el instante de inicio de esa matrícula. Un traslado posterior no cambia la
  base del mes actual. No se usa sin más el grupo actual de la ficha.
- La excepción individual activa de ese mes, incluido cero, reemplaza el
  monto grupal antes de aplicar la proporción. No hay arrastre de tarifas
  hacia meses sin configuración.
- Día normal configurable del 1 al 31 **en la vista previa de cada emisión**,
  inicialmente 5. Si el mes es más corto, se toma su último día. Es un dato
  guardado en esa cuota, no una configuración global que modifique deudas.
- Emisión posterior a ese vencimiento: fecha local real de emisión + cinco
  días calendario. En otro caso conserva el vencimiento normal. El estado
  Vencida empieza después de terminar la fecha de vencimiento, sin mora
  retroactiva, intereses automáticos ni suspensión deportiva/de cuenta.

Ejemplo: tarifa de 30.000, ingreso el 16/11, emisión el 22/11 y día normal 5:
30.000 × 15/30 = 15.000 CLP; vencimiento 27/11.

Una base cero queda registrada como **Beca completa**, sin deuda exigible ni
orden electrónica de cero pesos. Si una base positiva muy pequeña redondea a
cero, se informa **Sin cobro por redondeo**, sin presentarla como beca.

## Casos que se bloquean antes de emitir

No se crean cuotas de períodos futuros, de matrículas que aún no comienzan,
retiradas o suspendidas. Retiro/reingreso dentro del mismo mes y suspensiones
no financieras requieren revisión: no se inventa una política de devolución
o doble cobro. Retirar después no elimina cuotas ya emitidas.

La inicialización técnica de pertenencias de grupo no reconstruyó fechas
anteriores. Si no hay grupo conocido en la fecha de referencia y hace falta
tarifa grupal, la vista previa explica que falta historial y no permite emitir.
Una excepción individual explícita sí determina el monto sin inventar un
grupo histórico; la instantánea conserva grupo nulo en ese caso. No se
modifican períodos deportivos para conseguir que pase la emisión.

## Integridad, permisos y reintentos

`MonthlyCharge` conserva UUID, alumna, matrícula, mes, grupo conocido,
referencia y revisión de tarifa, base, resultado, días, vencimientos,
instantánea, emisor, hora y recibo de petición. `MonthlyChargeEvent` conserva
el evento de emisión. Las claves se protegen de borrado en cascada.
No hay endpoints de modificación, borrado, pago, anulación o devolución en
este bloque. No se declara que el propietario SQL no pueda modificar filas.

Unicidad SQL por alumna/mes y por emisor/petición. Importe, días y fechas
tienen restricciones de rango. Configuración y emisión comparten un bloqueo
financiero transaccional; además se bloquean actor y alumna. La API recalcula
en el servidor y no acepta importe, estado, actor o fecha del cliente.

La vista previa firmada con caducidad de diez minutos se liga a actor,
alumna, tarifa/revisión, matrícula, grupo histórico y día del servidor.
Cualquiera de esos cambios exige una vista previa nueva. No es una
autorización transferible: se vuelve a comprobar Súper Admin activo.
La auditoría y la cuota se insertan en una sola transacción; fallar la
auditoría revierte ambas.

Un reintento idéntico devuelve la cuota original incluso si la vista previa
ya caducó. Usar otro UUID para la misma alumna/mes o reutilizar uno con datos
distintos devuelve conflicto. Dos emisiones concurrentes no crean dos cuotas.
Esto protege la emisión contable; no afirma evitar dos cargos reales de una
pasarela, porque la integración de pagos aún no existe.

Solo Súper Admin puede obtener vistas previas y emitir. Consulta: Súper
Admin o apoderado con tutela vigente y facultad `can_pay`, independiente de
`can_view`. Retirar esa facultad, revocar tutela o terminar su vigencia corta
el acceso aunque el JWT aún sea válido. Docentes no consultan finanzas.
No se otorgan facultades automáticamente ni se alteran matrículas por deuda.
Las respuestas proyectan datos mínimos, sin login administrativo, tokens,
domicilio, RUN, teléfono ni instantánea interna. Usan `no-store` y paginación
de veinte filas con búsqueda/filtro mensual.

Rutas:

- `GET /api/mensualidades/`: consulta autorizada.
- `GET /api/mensualidades/opciones/`: selector administrativo paginado.
- `GET /api/alumnas/<id>/mensualidades/vista-previa/`: cálculo del servidor.
- `POST /api/alumnas/<id>/mensualidades/emitir/`: emisión con UUID y vista firmada.

Flutter muestra Mensualidades a Administración/apoderados y pide confirmación
antes de emitir. Un envío incierto conserva cuerpo y UUID en RAM al cerrar y
reabrir. Los controles quedan congelados hasta resolverlo. Conflicto exige
actualizar; una denegación borra datos visibles y expiración propaga salida.
No hay caché sensible persistente ni nueva APK.

## Evidencia

Pasaron 47 pruebas enfocadas en PostgreSQL temporal: 25 de mensualidades y
22 de tarifas, incluidos siete casos de concurrencia entre ambos módulos.
Cubren prorrateo inclusive, mes bisiesto, medio peso, beca y redondeo a cero,
traslado y mes siguiente, vencimiento tardío y meses cortos, inmutabilidad de
cuotas al cambiar tarifa, token caducado/falso/ajeno, revisiones, duplicados,
rollback, permisos independientes, tutela futura/vencida, retiro concurrente
y ausencia de suspensión por mora.
La base local de aplicación quedó intacta, sin conceder CREATEDB al usuario.

`club.0020_monthly_charges` pasó en la rama temporal de Neon
`br-flat-bar-bdurvxfr`, con vencimiento 24/11/2026 00:58:36 UTC. Se comprobaron
almacenamiento de cuota/evento y restricciones con el rol operativo, con
rollback de los registros sintéticos. Conservó nueve alumnas, matrículas,
tutelas, tarifas e historial, evaluaciones, asistencia y cuatro avisos de
ausencia. Las huellas de producción no cambiaron y la migración no se aplicó
allí durante el ensayo. La rama con caducidad no es un respaldo independiente.

La aplicación y la suite de 114 pruebas de widget compilan; las ocho nuevas
verifican consulta sin emisión por apoderada, confirmación, cancelación, beca,
historial insuficiente, reintento incierto, conflicto y pérdida de autorización.
Su ejecución nativa y las pruebas manuales tras despliegue quedan pendientes.
No se declaran cerradas HU09, la automatización periódica ni los pagos reales.
