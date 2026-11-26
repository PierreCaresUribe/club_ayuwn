# HU09 — Órdenes y acreditación verificadas en Flow Sandbox

Preparación posterior, aún desactivada y sin pago real verificado:
[demostración acotada de producción](FLOW_PRODUCTION_DEMO.md). El historial y las
claves de Sandbox se conservan separados de esa nueva capacidad.

Estado: checkout completo **en Sandbox** verificado el 24/11/2026; un único
abono de $11.000 CLP y actualización del saldo confirmados. Las pruebas nativas
de la interfaz Flow están verificadas en `FLOW_MOBILE.md`. No se habilita dinero
real ni se genera APK de distribución. `BANK_TRANSFERS.md` documenta el incremento
posterior de transferencias manuales de prueba y sus verificaciones pendientes.

## Alcance

Un apoderado activo con tutela vigente y facultad `can_pay` inicia el pago
completo de **un** concepto ya emitido. Puede ser una mensualidad ordinaria o
un extraordinario exigible. No se cobran becas de $0 ni conceptos programados
para un mes futuro. Administración supervisa y verifica; no inicia pagos en
nombre de apoderados. Docentes no acceden a la información financiera.

El backend obtiene el importe de la deuda, fija CLP, Sandbox, referencia UUID,
callbacks y vigencia de 30 minutos. El cliente solo envía `request_id` UUID y
correo de contacto del pagador. Ese correo no cambia su identidad, cuenta,
tutela ni permisos; se enviará a Flow y debe pertenecer a quien realiza la prueba.
Nunca se sustituye automáticamente por un correo de terceros o de una alumna.
No se almacenan datos de tarjeta ni se reciben en Django.

## Reserva, creación y reintentos

`FlowOrder` se guarda **antes** del POST a Flow, con importe, deuda, responsable,
recibo HMAC, referencia y huella de la API Key del comercio. La llamada externa
ocurre fuera de la transacción financiera. La unicidad de orden activa por
concepto, el recibo por apoderado y el bloqueo financiero serializan solicitudes
simultáneas. Un segundo envío no vuelve a llamar a `payment/create`.

Si se pierde la respuesta, la orden queda por confirmar. No se la declara
rechazada ni se crea otra. Se consulta por la referencia guardada mediante
`payment/getStatusByCommerceId` cuando no existe token. No conocer una orden
todavía no prueba que el proveedor no la haya creado. Una orden incierta sin
token puede requerir conciliación administrativa; no se inventa un enlace.

El enlace devuelto debe pertenecer exactamente a `https://sandbox.flow.cl`,
sin redirección, usuario, query ni fragmento en la URL base. Solo su creador,
todavía autorizado, recibe el enlace de checkout pendiente y vigente. Otro
apoderado autorizado puede consultar el estado, pero no ve ese enlace ni el
correo del primero. No se genera otra orden mientras exista una incierta.
La caducidad local retira el enlace; por sí sola no acredita anulación en Flow.

## Confirmación y acreditación

La confirmación tiene una capacidad aleatoria por orden, independiente del JWT,
guardada como SHA-256. Viaja en la query de la URL de callback; Gunicorn registra
solo la ruta, sin query ni cuerpos. Un callback sin capacidad válida no consulta
a Flow. El token recibido es únicamente un aviso: Django consulta activamente
`payment/getStatus` y valida el resultado contra su propia orden.

Solo un estado 2 verificado, con referencia, monto entero CLP y número de orden
consistentes, permite acreditar. La API Key debe coincidir con la huella guardada;
la respuesta se obtiene autenticada con las claves de ese comercio. Este MVP
usa un comercio directo: respuestas de comercios asociados (`merchantId` no vacío)
quedan sin acreditar. No se habilita modo integrador ni producción.

`PaymentCredit` acredita el importe completo a un único concepto. Orden,
acreditación y evento se guardan atómicamente bajo el bloqueo financiero.
La unicidad por concepto y por orden impide dos imputaciones. Callbacks repetidos
y consultas concurrentes conservan una acreditación y su evento. Un segundo
cargo real verificado se conserva como excedente, sin reasignarlo ni devolverlo.
Administración debe conciliarlo; no existe todavía un flujo de devolución.

Una respuesta tardía pendiente/rechazada no revierte un pago ya confirmado.
Un timeout conserva seguimiento y nunca significa pagado, rechazado o devuelto.
Un dato discordante queda en revisión. El retorno de navegador es una página
genérica: no acredita, no muestra token, no toma parámetros de éxito como prueba.

## Consulta y trazabilidad

“Mis cobros” conserva los conceptos originales y sus importes. Los acreditados
se muestran como **Pagado en pruebas**, dejan de sumar al pendiente/vencido y
no ofrecen otro pago. No se cambia el estado deportivo de la alumna.
La CTE de apoderados sigue obteniendo filas y totales en una instantánea SQL;
las listas administrativas anotan existencia de acreditación sin una consulta
adicional por cada concepto. Los filtros y permisos anteriores se conservan.

Rutas:

- `POST /api/cobros/monthly|extraordinary/<uuid>/orden-flow/`: apoderado autorizado.
- `GET /api/pagos/flow/ordenes/<uuid>/`: consulta autorizada; GET no verifica ni acredita.
- `POST /api/pagos/flow/ordenes/<uuid>/consultar/`: reconsulta autenticada con cuerpo `{}`.
- `GET /api/pagos/flow/ordenes/`: administración, paginación de veinte.
- `POST /api/pagos/flow/confirmacion/<uuid>/?nonce=...`: aviso del proveedor con token.
- `/pagos/flow/retorno/`: retorno genérico sin modificación financiera.

El detalle de administración incluye los veinte eventos más recientes y el ID
del apoderado responsable. Los apoderados no reciben esa auditoría interna.
Los fallos del proveedor conservan solo estado HTTP y, si existe, código numérico
de Flow en la auditoría interna. No se almacenan su mensaje, cuerpo ni URL firmada.
Se distingue fallo de creación de fallo de verificación. Esos códigos ayudan al
diagnóstico y por sí solos no liberan una orden incierta ni prueban ausencia de cobro.
No se publican API Keys, Secret Keys, correo del pagador, token suelto ni capacidad
del callback. El enlace de checkout sí contiene el token requerido por Flow;
es sensible y no debe copiarse a registros, chats o capturas públicas.

## Evidencia y límites

Se verificaron 107 pruebas del conjunto de pagos y regresión; tras ampliar los
casos de concurrencia y la consulta de auditoría se verificaron 56 enfocadas
(37 de órdenes/pagos y 19 de conexión), sin omisiones. Los grupos se solapan;
no se suman como ejecuciones independientes de una misma prueba. PostgreSQL
temporal separado; la base local de uso permaneció intacta. `manage.py check`
y `makemigrations --check --dry-run` correctos.

`0022_flow_orders` pasó en la rama Neon `br-snowy-waterfall-bdcoz1nr`, con
caducidad 25/11/2026 15:28:41 UTC. Se comprobaron almacenamiento con el rol
operativo y restricciones, revirtiendo las filas sintéticas. Las nueve alumnas,
cuotas, extraordinarios, tutelas e historial se conservaron. Las huellas de
producción no cambiaron; no se aplicó la migración en producción durante el ensayo.

La migración `0022_flow_orders` crea solo tablas/índices: no genera órdenes,
créditos ni cobros y no recalcula los existentes. Se ensaya primero en rama
temporal de Neon, conservando las huellas de producción y filas anteriores.
Las inserciones de comprobación SQL se revierten y no representan pagos.

Las pruebas con proveedor simulado incluyen firma, destinos permitidos, monto
completo, control por objeto, caducidad/timeout, recibos, confirmación temprana,
dos solicitudes y confirmaciones simultáneas, reserva visible desde otra conexión
antes de la llamada externa, discordancias, excedentes, auditoría/rollback,
consulta consolidada y regresión de tarifas/cobros existentes.

Pendientes: pagos conjuntos, pagos externos verificados, correcciones/devoluciones autorizadas,
recordatorios y decisión RC03. No se declara cerrada HU09 ni se habilita dinero real.

Primer intento manual: Martina, extraordinario por $11.000 CLP. La app conservó
la orden como creación por confirmar y no abrió checkout. El registro inicial
solo informó `provider_rejected`, sin conservar el código HTTP/negocio específico.
Se añadió diagnóstico acotado y se verificaron 59 pruebas enfocadas (40 de pagos,
19 de conexión). No se borró ni liberó la orden basándose únicamente en ese
error genérico.

El diagnóstico aislado del 24/11/2026 reprodujo HTTP 400, código Flow `1620`:
correo del pagador no válido. El usuario también verificó que el panel de Sandbox
no mostraba la orden. No se realizó ningún pago durante el diagnóstico.

La creación con rechazo explícito `400/1620` se conserva como intento rechazado,
sin crédito financiero, y permite un nuevo recibo con correo corregido. Reenviar
el recibo anterior devuelve su mismo resultado. Una respuesta incierta, otro
código de error o un `1620` obtenido al consultar estado no libera el intento.
Una confirmación temprana verificada nunca se sustituye por ese rechazo.

Para el incidente antiguo existe el comando administrativo
`review_flow_email_rejection --actor <superadmin> --order-id <uuid> --evidence <archivo>`.
Por defecto simula y revierte sus escrituras. `--apply` exige además
`--confirmed-no-order-in-panel`: el operador debe revisar externamente la ausencia
de orden y que el diagnóstico corresponda al caso. Solo admite Sandbox, intento
antiguo incierto con rechazo inicial genérico, sin identidad de Flow ni crédito.
Conserva los eventos anteriores y registra actor y huella de evidencia. Es una
revisión administrativa explícita, no una confirmación de estado emitida por Flow.
No hay endpoint público de recuperación ni cancelación automática por timeout.

Se verificaron 65 pruebas enfocadas tras este ajuste. No cambia el esquema ni requiere recompilar Flutter:
el botón existente «Nuevo intento» permite corregir el correo.

El 24/11/2026 se completó el pago de prueba del extraordinario de $11.000 CLP
desde Flutter, Flow Sandbox, Django en Render y PostgreSQL en Neon. La consulta
de solo lectura confirmó una orden `paid`, un único abono de $11.000 y el evento
`verified_paid`; el intento antiguo rechazado conserva cero abonos. Pierre
confirmó el retorno a la app, «Pagado en pruebas» y la exclusión del concepto del
total pendiente tras actualizar Mis cobros. La página de retorno por sí sola no
confirmó el pago. El medio seleccionado en el simulador no se identificó; no se
declara probado específicamente el ingreso de tarjeta ni un pago con dinero real.
Las 20 pruebas nativas de Flow y las 19 de mensualidades/cierre de sesión ya
habían sido confirmadas por Pierre en ejecuciones separadas.

Fuentes: [crear órdenes](https://developers.flow.cl/en/docs/tutorial-basics/create-order),
[estados y consultas](https://developers.flow.cl/en/docs/tutorial-basics/status),
[confirmación](https://developers.flow.cl/en/docs/tutorial-basics/order-confirmation).
