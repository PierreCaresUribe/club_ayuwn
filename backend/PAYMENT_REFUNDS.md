# HU09: registro administrativo de devoluciones Flow

Decisión del MVP: Súper Admin registra devoluciones totales o parciales **ya completadas y verificadas en el portal de Flow**. Django no ejecuta reembolsos ni llama a la API de Flow en este flujo. La confirmación es administrativa, no una verificación automática independiente del proveedor.

## Comportamiento

- Desde Historial de pagos → Detalle → Consultar o registrar devoluciones.
- Solo pagos Flow confirmados y acreditados. Transferencias e intentos pendientes, inciertos o excedentes sin conciliar no califican.
- Las devoluciones de excedentes verificados se registran en el flujo separado
  de [conciliación](FLOW_EXCESS.md), con presupuesto propio y la misma unicidad
  de referencia. No se mezclan con el resumen del pago acreditado.
- Importe CLP entero positivo; suma acumulada como máximo igual al pago original. Se deriva Sandbox/producción de la operación original.
- Número de reembolso Flow (`flowRefundOrder`, numérico, distinto del número del pago), fecha efectiva, motivo y confirmación expresa de que corresponde al pago y aparece completado en Flow. No basta el estado creado/aceptado ni una solicitud pendiente.
- Se muestra la orden de pago Flow a Administración para contrastarla. No se pide ni almacena un token de devolución, cuenta bancaria, certificado o tarjeta.
- Fecha efectiva entre la confirmación del pago en la app y el día actual del servidor. Fecha de registro y actor se generan en Django; el reloj del dispositivo no los determina.
- Referencia única por entorno, normalizada sin ceros iniciales. Solicitud UUID idempotente por administrador; otro contenido con el mismo identificador produce conflicto.
- Bloqueo financiero compartido y de filas, comprobación del total esperado: dos solicitudes concurrentes no superan el pago ni sobrescriben silenciosamente la información consultada.
- Registro y evento de auditoría atómicos. Permisos operativos PostgreSQL solo SELECT/INSERT en ambas tablas nuevas; sin UPDATE/DELETE. Relación protegida con el pago original.

## Contabilidad y consulta

El pago y su acreditación no se borran ni se modifican. El historial distingue **pago original**, **devuelto acumulado** e **importe restante del pago**; este último no es una deuda ni calcula comisiones del proveedor. La devolución no reabre el cobro ni permite pagarlo de nuevo, anularlo o corregirlo como impago.

Apoderados con facultad financiera vigente consultan importes y fechas, con actor «Administración». Número de reembolso y motivo administrativo se reservan al Súper Admin. Autorización reevaluada en cada solicitud; listas paginadas, sin tokens, claves o contactos del pagador.

`GET/POST /api/pagos/flow/<order_uuid>/devoluciones/`

POST: `request_id`, `amount`, `expected_refunded_amount`, `reference`, `refunded_on`, `reason`, `verified_completed: true`. Campos desconocidos rechazados. Ante respuesta incierta, la interfaz conserva el mismo cuerpo/UUID para reintentar. Un resultado HTTP denegado o un recibo incompatible no se presenta como éxito.

## Alcance de la verificación

Administración contrasta en Flow el estado completado, número, importe, fecha y pago de origen. El sistema valida permisos, coherencia, presupuesto y duplicados; no puede comprobar por sí solo una declaración humana falsa. La API pública `refund/getStatus` documenta importe/estado/referencia de reembolso pero no un identificador del pago de origen en su respuesta: no se toma un token arbitrario como prueba del vínculo.

Referencia técnica: [API oficial de Flow](https://www.flow.cl/docs/apiFlow.yaml?v=6), esquemas `RefundStatus` y servicios `/refund/*`. Automatizar el movimiento de dinero y resolver excedentes no acreditados requiere un bloque adicional.

## Despliegue y prueba

Migración `0028_payment_refunds`; mantiene los comandos Build/Start de `RENDER_STARTUP.md`. No requiere claves ni variables nuevas. La migración se verifica en una rama temporal aislada de Neon antes del despliegue; producción solo cambia con el despliegue habitual.

Las pruebas automatizadas usan pagos y devoluciones sintéticos en bases temporales. No solicitan ni ejecutan devoluciones reales. Para una prueba manual, primero debe existir un reembolso realmente completado en el entorno Flow correspondiente; no inventar referencias en la base de demostración real.
