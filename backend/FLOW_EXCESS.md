# HU09 — Conciliación administrativa de pagos excedentes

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


Incremento del MVP solicitado por Pierre para completar pendientes relacionados.
Extiende el registro de devoluciones totales/parciales ya verificado; no establece
una política institucional de reasignación de dinero ni modifica los informes 1/2.

## Qué se registra

Un excedente es un pago que Django verificó con Flow pero no acreditó como otro
abono a la deuda: por ejemplo, esta ya tenía un pago o estaba anulada. La orden
conserva el estado `excess`, su monto y su historia. Nunca se crea otro crédito
desde este flujo, ni se anula, reabre, reasigna o corrige el cobro original.

Administración accede desde **Mensualidades → Revisar intentos de Flow → intento
excedente → Conciliar excedente**. Puede:

1. Registrar una gestión y su próximo paso mediante una nota obligatoria. Esto
   no prueba devolución ni cierra el caso.
2. Registrar una devolución parcial o total ya completada y contrastada en Flow,
   indicando importe CLP, número de reembolso, fecha efectiva, motivo y
   confirmación expresa de su correspondencia con la orden mostrada.

La suma devuelta no supera el excedente recibido. Una devolución parcial conserva
el saldo por devolver y el caso abierto. La totalidad registrada deriva el cierre
administrativo; no existe un botón para ignorar el saldo o cerrarlo sin constancia.
Un caso cerrado deja «Por revisar», pero sigue en «Todos» y «Excedentes».

No se solicita ni ejecuta dinero mediante la API de Flow en este bloque. La
verificación de devolución es administrativa, como en el flujo anterior; el
sistema no detecta una declaración humana falsa ni verifica independientemente
la correspondencia de una referencia arbitraria con la orden.

## Controles

- Solo Súper Admin activo consulta el caso o registra gestiones/devoluciones.
  Apoderados y docentes reciben denegación; el apoderado conserva en el intento
  únicamente un resumen de importes, sin referencias ni notas administrativas,
  bajo su autorización financiera vigente.
- Solo órdenes `excess`, con identificador de Flow y evento `verified_excess`,
  y sin crédito propio. Órdenes inciertas, pendientes, pagadas/acreditadas o no
  verificadas no califican para este endpoint.
- Se reutiliza `PaymentRefund`, con exactamente uno de dos orígenes: un crédito
  o una orden excedente. Una restricción PostgreSQL impide ambos o ninguno.
  Su referencia normalizada es única por entorno para todos los reembolsos,
  incluso entre los dos flujos; no hay dos registros contables de la misma referencia.
- UUID idempotente, digest del contenido y revisión del acumulado esperado.
  El bloqueo financiero compartido y la transacción protegen el presupuesto ante
  dos administradores concurrentes. El entorno se toma de la orden, nunca del cliente.
- La fecha efectiva se limita entre la confirmación del excedente y hoy, según el
  servidor. La fecha de registro y el responsable no se reciben del dispositivo.
- `FlowExcessReviewEvent`, `PaymentRefund` y `PaymentRefundEvent` son evidencia
  protegida contra UPDATE/DELETE/TRUNCATE del rol operativo. No se escriben notas,
  contactos o referencias de devolución en notificaciones.
- Historiales paginados de veinte. Respuestas `no-store`. Una nueva denegación
  elimina la información visible. La interfaz conserva cuerpo/UUID tras respuesta
  incierta y no anuncia éxito; un conflicto exige recargar.

## API y despliegue

- `GET /api/pagos/flow/<uuid>/conciliacion/` — caso, resumen y dos historiales,
  con `review_page` y `refund_page` opcionales.
- `POST .../conciliacion/revisiones/` — `request_id`, `note`.
- `POST .../conciliacion/devoluciones/` — los campos de `RefundInput` usados por
  las devoluciones acreditadas: monto, acumulado esperado, referencia, fecha,
  motivo y `verified_completed: true`.

Migración `club.0033_flow_excess_reconciliation`. Sin variables ni claves nuevas.
Los comandos Build/Start habituales de Render migran con el propietario y después
aplican/verifican los permisos restringidos. La migración se comprobó en una rama
temporal de Neon, preservando las filas originales de ocho tablas y las de su
padre. El despliegue de este incremento aún requiere el commit y deploy habituales.

## Evidencias y límites

118 pruebas de backend aprobadas en PostgreSQL aislado: concurrencia, referencia
compartida, límites, reintentos, permisos, preservación del crédito, pagos y
devoluciones previos. Registro y reintento comprobados con el rol operativo y tres
intentos reales de mutar/borrar la nueva auditoría rechazados. 65 pruebas de
interfaz aprobadas en el motor Flutter instalado, incluidas siete nuevas del caso,
revisión administrativa, devoluciones previas, pago Sandbox/real e historial.
Análisis Dart de siete archivos sin errores ni advertencias; compilación web correcta.

Las pruebas automatizadas no movieron dinero ni solicitaron reembolsos reales.
La prueba manual desplegada sigue pendiente. No crear un excedente financiero
falso ni inventar referencias de devolución en la base real para demostrarlo.

Queda fuera de este incremento RC03: reasignar un excedente o resolver la
reversión contable de una transferencia previa. No se toma esa decisión por
inferencia ni se ejecuta una reasignación automática.

Fuentes de código/prueba: `club/flow_excess.py`, `club/tests_flow_excess.py`,
`club/payment_refunds.py`, `club/flow_order_views.py`, `config/audit_permissions.py`,
`mobile/lib/flow_excess_page.dart` y `mobile/test/flow_excess_test.dart`.
