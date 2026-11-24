# HU09 — Conexión inicial con Flow Sandbox

Este bloque prepara únicamente la comprobación autenticada de conexión.
No crea órdenes, no acredita pagos y no modifica deudas. `FLOW_ENABLED=false`
debe conservarse. No hay cambios en Flutter ni en el esquema de PostgreSQL.

## Configuración privada

En Render se guardan `FLOW_API_KEY` y `FLOW_SECRET_KEY` de la cuenta **Sandbox**,
`FLOW_ENVIRONMENT=sandbox` y `FLOW_ENABLED=false`. No se envían a Flutter,
GitHub Actions ni al repositorio. No se reutilizan las claves de Django/JWT o
de la tarea de mensualidades. Las variables guardadas con Save only se cargarán
al desplegar este código. La ausencia de claves no impide iniciar Django.

## Comprobación

`POST /api/pagos/flow/comprobar/`, cuerpo `{}`, requiere JWT vigente de un Súper
Admin activo. Una docente, apoderado o usuario anónimo no contacta al proveedor.
Cambiar el rol, desactivar la cuenta o revocar la sesión retira la autorización.
La ruta no acepta parámetros, fechas, claves, tokens, montos o hosts del cliente.

Django consulta `GET https://sandbox.flow.cl/api/payment/getTransactions` con
la fecha del servidor en Santiago, inicio cero y límite uno. Firma todos los
parámetros excepto `s`, ordenados alfabéticamente y concatenados como nombre/valor,
mediante HMAC-SHA256 con la Secret Key. No reintenta automáticamente.

El cliente usa HTTPS con certificados verificados mediante certifi, rechaza
redirecciones, limita la respuesta a 64 KiB y espera un máximo de 15 segundos.
Respuestas no JSON, campos duplicados, números no finitos y estructuras
inesperadas no confirman conexión. Tampoco la confirman un timeout o un rechazo
del proveedor. No se imprimen URLs firmadas, cuerpos recibidos, claves ni datos
de pagadores; el proveedor recibe la API Key en la consulta como exige su contrato.
No activar registros detallados de tráfico saliente que expongan esa consulta.

La respuesta administrativa solo contiene `connected`, `environment`,
`payment_creation_available=false` y fecha/hora de comprobación. Los errores
devuelven HTTP 503 con un código interno acotado y una explicación genérica.
`provider_rejected` significa que Flow rechazó la consulta; no prueba por sí solo
que la contraseña o un pago sea inválido. `connection_unconfirmed` exige reintentar
la comprobación. No se modifica estado financiero en ningún caso.

## Alcance y siguiente bloque

La comprobación de este documento no crea órdenes ni acredita pagos. El flujo
posterior se describe en `FLOW_PAYMENTS.md`. La validación nativa de los botones de Flutter,
la prueba completa de checkout, pagos reales y devoluciones siguen pendientes.
El regreso del navegador y una notificación no prueban por sí solos un pago.

Incremento posterior: `FLOW_PAYMENTS.md` documenta las órdenes, confirmaciones y
acreditación de prueba preparadas en el backend. Este endpoint de comprobación
continúa siendo de solo lectura. Con `FLOW_ENABLED=true` informa disponibilidad
de creación; con `false` sigue disponible para revisar credenciales sin pagar.

## Verificación

**19 pruebas pasadas, sin omisiones**, en PostgreSQL temporal separado de la base
local de la aplicación, que quedó intacta. Proveedor simulado: firma contra vector independiente,
TLS, rechazo de redirecciones, errores y respuestas malformadas, límites de
respuesta, privacidad, permisos vigentes y conservación de cuotas.
Conexión **real** comprobada por el agente tras el despliegue de `d638b4b`:
Render respondió `connected=true`, `environment=sandbox` y
`payment_creation_available=false`, con fecha del servidor
**24/11/2026 12:10:46** (Santiago). El endpoint ejecutó la consulta autenticada
real a Flow; las claves permanecieron en Render. La sesión temporal de
administración usada para la comprobación se revocó al terminar.
No se crearon órdenes, pagos ni acreditaciones. Esta evidencia complementa
las 19 pruebas con proveedor simulado; no prueba todavía un pago completo.

Fuentes oficiales consultadas el 24/11/2026:
[firma y ambientes](https://developers.flow.cl/en/docs/intro),
[API y getTransactions](https://developers.flow.cl/api).
