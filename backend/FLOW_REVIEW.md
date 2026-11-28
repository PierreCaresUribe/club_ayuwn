# HU09 — Revisión administrativa de intentos Flow

> Actualización de alcance — 27/11/2026: el panel ofrece únicamente Por revisar,
> Todos, Pendientes, Pagados, Rechazados y Anulados. Se retiraron los filtros
> específicos Sin confirmar, Requieren revisión y Excedentes y el acceso desde
> la aplicación a Conciliar excedente. Las condiciones internas se conservan
> en Por revisar y en el detalle para no ocultar incidencias ni habilitar pagos
> repetidos. El detalle permite consultar Flow, pero no registrar devoluciones
> de excedentes. El código de conciliación, sus endpoints protegidos y los
> registros anteriores se conservan por compatibilidad; no se borran datos ni
> migraciones. La demostración aislada conserva su versión histórica y simulada.
> Lo que sigue documenta el incremento anterior, no la navegación vigente.


Panel para Súper Admin desde Mensualidades: **Revisar intentos de Flow**.
Lista intentos, no abonos: un intento rechazado y otro pagado del mismo concepto
son registros distintos; el historial de pagos sigue mostrando solo imputaciones.
No agrega cuentas, deudas, órdenes ni permisos a docentes o apoderados.

## Consulta y seguimiento

Reutiliza `GET /api/pagos/flow/ordenes/`, detalle y reconsulta ya existentes.
La colección admite `state` y `search`, con paginación de veinte. Sin `state`
conserva la consulta anterior de todos los intentos. Flutter solicita inicialmente
`attention`: creación, sin confirmar, pendiente, revisión y excedente. También
permite consultar estados terminados mediante «Todos» o un filtro concreto.

Administración recibe alumna, concepto y nombre del apoderado responsable.
Esos datos administrativos adicionales no se incorporan al detalle del apoderado.
No se devuelve correo del pagador, claves, token suelto ni enlaces de checkout
para Administración. Los nombres de acceso no se presentan como nombre público.

Abrir el intento hace un GET nuevo. «Comprobar estado» envía exclusivamente `{}`
al endpoint de verificación de ese UUID y vuelve a cargar el detalle y los
últimos veinte eventos. Cada solicitud administrativa válida añade un evento
`admin_recheck`, con ID del actor obtenido de la sesión y fecha de servidor.
Los resultados continúan pasando por la verificación de referencia, comercio,
importe y moneda antes de aplicar un abono. Una repetición no duplica crédito.

Una respuesta incierta conserva el intento y se comunica como no confirmada.
La vigencia inicial se muestra como información; no se deriva una anulación
del reloj del teléfono. Una denegación limpia la información mostrada; el diálogo
y su fondo no reutilizan la lista anterior como detalle autorizado.
La expiración de sesión se propaga al inicio de sesión.

El incremento [FLOW_EXCESS.md](FLOW_EXCESS.md) permite registrar seguimiento y
devoluciones del excedente verificadas por Administración; la totalidad
registrada cierra el caso administrativo y lo retira de «Por revisar».
No ejecuta devoluciones ni reasignaciones; RC03 sigue sin resolverse automáticamente.
La consulta no crea una orden de reemplazo. La reconsulta periódica se prepara en
[SCHEDULED_FLOW_RECHECK.md](SCHEDULED_FLOW_RECHECK.md), con activación independiente.
La conciliación extraordinaria permanece pendiente.

## Evidencia y despliegue

90 pruebas enfocadas de backend aprobadas, sin omisiones: ocho nuevas del panel,
46 de órdenes/pagos Flow, 19 de conexión y 17 de transferencias. Se verificaron
filtros, nombres, rol vigente, datos privados, reconsultas auditadas, incertidumbre,
un solo abono, restricciones de cuerpo y regresión de ambos mecanismos de pago.
PostgreSQL temporal separado; base local intacta.

Compilación Dart de la aplicación y de siete pruebas nuevas de interfaz correcta.
Pierre confirmó 18 pruebas nativas de Flutter aprobadas: revisión y mensualidades.
El panel está desplegado en Render. Pierre confirmó los filtros, la consulta
del intento pagado y la reconsulta. Neon confirmó tres solicitudes administrativas
auditadas con el ID del responsable, un único abono de Flow y el abono de
transferencia anterior intacto. La consulta autenticada también verificó cero
casos por revisar, dos intentos en «Todos» y denegación del panel al apoderado.
No hubo migraciones nuevas. Los informes académicos no se modifican y no se
genera una APK de distribución.
