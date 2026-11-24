# HU09 — Mis cobros para apoderados

Pierre señaló que un cobro extraordinario no debe quedar escondido detrás de
otro menú para un apoderado. Este incremento reúne mensualidades ordinarias y
extraordinarios en **Mis cobros**, manteniendo separados los conceptos y sus
importes. Administración conserva las pantallas de configuración/registro.
No es un rediseño general ni modifica los informes académicos.

## Consulta y totales

`GET /api/mensualidades/` mantiene la consulta administrativa de ordinarias.
Para un apoderado devuelve una vista consolidada con `consolidated=true`, filas
con `kind=monthly|extraordinary` y resumen del servidor. Los endpoints separados
de extraordinarios se conservan con sus controles; el apoderado no necesita
abrir esa pantalla para descubrir una obligación.

Cada concepto conserva UUID/tipo, alumna, período de referencia, mes de cobro,
importe, vencimiento y estado. La unión no convierte un extraordinario en una
mensualidad ni altera cuotas, conceptos, eventos o facultades. El filtro mensual
usa mes de cobro: un concepto de noviembre programado para diciembre aparece
en diciembre, sin perder su período original de noviembre.

Resumen, para todas las filas de la consulta y no solo la página:

- `payable_amount`: montos positivos ya exigibles por mes de cobro, incluidos
  los vencidos. Es el **Total pendiente actual** mostrado.
- `overdue_amount`: parte de ese total cuyo vencimiento ya terminó; no se
  vuelve a sumar como deuda adicional.
- `scheduled_amount`: montos de meses de cobro futuros, separados del total
  actual. Se muestran como programados.
- Becas/cuotas sin cobro siguen visibles y no incrementan importes pendientes.

Las fechas se evalúan en horario del club con el reloj del servidor. Los
conceptos actuales se ordenan por vencimiento, antes de los programados.
La paginación es de veinte y la búsqueda/filtros afectan filas y resumen de
la misma manera; la interfaz identifica el resumen como de esa consulta.
Incremento posterior: `FLOW_PAYMENTS.md` incorpora acreditaciones verificadas
de Flow Sandbox. Los conceptos acreditados permanecen visibles como “Pagado en
pruebas” y ya no incrementan los totales pendientes o programados. Este cambio
no resta automáticamente un importe por crear una orden o abrir el navegador.

## Seguridad y consistencia

Se exige cuenta activa y tutela vigente con `can_pay`, independiente de
`can_view`. Cada fuente aplica ese alcance antes de combinar filas. Docentes
no consultan finanzas. Una alumna ajena indicada expresamente devuelve 404;
revocar la facultad o tutela retira tanto los conceptos como sus importes del
resumen en la siguiente consulta, con JWT todavía vigente.

Una CTE SQL parametrizada obtiene las dos fuentes, total de filas, sumas y
página en una sola instantánea. Evita mezclar la lista de un momento con
sumas de otro, duplicar por tutelas o sumar solo la página. No carga todas las
filas en Python. La consulta proyecta datos mínimos: no selecciona motivo
administrativo de extraordinario, JSON de instantánea, usuario de acceso,
contactos, domicilio o RUN. La búsqueda escapa comodines literales.

Flutter muestra Mis cobros en el inicio del apoderado, resumen y conceptos en
la misma pantalla. No ofrece emisión ni un menú adicional obligatorio para
extraordinarios. Administración mantiene sus acciones y nombres existentes.
Se limpia lista/resumen al actualizar, ante errores/denegaciones y al expirar
la sesión. Una respuesta antigua sin contrato consolidado no se presenta como
una cuenta completa o saldo cero. No se persisten datos sensibles ni se
generó otra APK.

## Verificación

Pasaron 53 pruebas enfocadas en PostgreSQL temporal: seis del consolidado,
22 de extraordinarios y 25 de ordinarias. Comprueban combinación de conceptos,
sumas actuales/vencidas/programadas, paginación con total completo, mes de
cobro distinto del de referencia, beca cero, permisos independientes,
revocación, privacidad y denegación de alumna ajena/docente. La base local de
la aplicación quedó intacta. No se requieren migraciones ni cambios de datos.

La suite de 127 pruebas de widget compila. Dos nuevas verifican la lista
unificada sin menú secundario y la limpieza simultánea de totales/conceptos
ante denegación. Pierre ejecutó y confirmó las 19 pruebas nativas enfocadas
(mensualidades y sesiones), y confirmó el despliegue de `8bfd5ee` y el cambio
a la vista unificada. La consulta de Camila había sido comprobada antes del
ajuste y su visualización unificada quedó confirmada después. Los valores
de resumen, paginación y revocación están respaldados por las pruebas
automatizadas; no se atribuye una nueva prueba manual de cada caso.
No se afirma haber ejecutado de nuevo toda la suite de 127 widgets.
