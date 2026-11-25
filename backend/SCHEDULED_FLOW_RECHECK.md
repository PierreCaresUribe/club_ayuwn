# Reconsulta programada de Flow Sandbox — HU09

Estado al 24/11/2026: desplegado y habilitado por Pierre en Render y GitHub.
Ejecución manual completa GitHub → Render → Flow Sandbox confirmada.
Primera ejecución automática de evento `schedule` pendiente de observar.
114 pruebas enfocadas aprobadas, sin omisiones, en PostgreSQL temporal; base local
intacta. Incluyen el programador, pagos Flow, conexión, mensualidades y transferencias.
No se genera APK ni se modifican informes académicos.

Migración `0024_flow_recheck_runs` verificada en la rama temporal
`br-gentle-snow-bdmaafiu` (caduca el 25/11/2026 a las 22:23 de Santiago).
Se conservaron las filas de negocio, nueve alumnas y dos abonos existentes;
inserción, cierre y restricciones de recibos probados con el rol de ejecución y
revertidos. Huellas de producción intactas durante el ensayo aislado. El despliegue
posterior aplicó la migración productiva: las consultas firmadas y sus recibos
funcionaron en remoto.
Compilación Dart de la aplicación correcta; no sustituye pruebas nativas de Flutter.

## Comprobación remota

La simulación firmada no encontró pendientes. La prueba funcional verificó la
orden Sandbox ya pagada; el historial de pagos y la cantidad de órdenes se
conservaron. Quedó un evento `scheduled_probe` y las sesiones de comprobación
se revocaron. Una petición sin firma fue denegada.

Pierre confirmó `FLOW_RECHECK_JOB_ENABLED=true` en Render y la variable de
repositorio `FLOW_RECHECK_SCHEDULE_ENABLED=true`. Después ejecutó manualmente
el workflow en `main`, modo `apply`, con este resultado:

```json
{"mode":"apply","eligible":0,"checked":0,"confirmed":0,"unconfirmed":0,"paid":0,"review":0,"probe":"confirmed"}
```

Demuestra la conexión completa y la comprobación funcional sin un nuevo abono.
No demuestra todavía la recuperación remota de una orden pendiente ni que una
ejecución de evento `schedule` haya ocurrido. Esos límites se mantienen explícitos;
no se declara completada toda HU09.

## Alcance

GitHub Actions llama por HTTPS a `POST /api/jobs/flow-reconsulta/` cada tres horas
(minuto 37 UTC). Procesa hasta tres órdenes existentes en `creating`, `unknown`,
`pending` o `review`, con al menos quince minutos sin eventos. Prioriza las que
llevan más tiempo sin actividad. Cada consulta pasa por la verificación existente
de comercio, referencia, importe, moneda y estado antes de registrar un abono.
Los estados finales y excedentes no entran en esta cola.

Si no encuentra pendientes, comprueba una orden pagada que ya tenga un abono.
Esta prueba funcional (`probe`) detecta fallos de conexión o credenciales aun
cuando no haya pagos nuevos. Su resultado no se suma como un nuevo pago.
Si no existe una referencia pagada informa `no_reference`; eso no demuestra la
conexión con Flow. No se crean órdenes para realizar esta comprobación.

Modos manuales: `simulation` solo cuenta candidatos; `probe` comprueba una
referencia pagada; `apply` procesa pendientes y, si no hay ninguno, hace la prueba
funcional. `confirmed` significa respuesta del proveedor validada, no necesariamente
pago: una orden puede continuar pendiente. `paid` cuenta órdenes verificadas como
pagadas; la unicidad del abono evita acreditarlas dos veces.

## Controles y límites

- Reutiliza `MONTHLY_JOB_SECRET` y el Súper Admin activo configurado en
  `MONTHLY_JOB_ACTOR`. La firma incorpora un propósito distinto, método, ruta,
  timestamp y cuerpo exacto: una solicitud de mensualidades no sirve aquí.
  HTTPS, clave independiente de Django/JWT/Flow y tolerancia de cinco minutos.
- El servidor no acepta elegir orden, importe, responsable, fecha ni callback.
  La respuesta solo incluye contadores. GitHub no recibe claves de Flow ni de DB.
- `FlowRecheckRun` conserva UUID, modo, responsable, orden, resultado y fechas
  de servidor. Los reintentos de transporte conservan el mismo UUID. Una ejecución
  completada devuelve su resultado guardado; una en curso responde 409.
- La reserva y su auditoría se confirman antes del HTTP a Flow. Ninguna transacción
  ni bloqueo financiero se mantiene durante esa petición. Un fallo entre reserva
  y cierre puede dejar una ejecución `started`; su repetición no inicia otra consulta.
  Una ejecución posterior con otro UUID puede retomar la orden tras el intervalo.
- No cancela por vencimiento local, no crea órdenes nuevas, no reembolsa ni
  reasigna excedentes. La incertidumbre conserva el estado y se informa como fallo
  de la tarea. RC03 continúa pendiente. Callback y revisión manual siguen disponibles.
- Workflow sin ejecuciones solapadas, seis minutos de límite y hasta tres intentos
  de transporte por solicitud. Una interrupción conserva los recibos ya confirmados.
  Los eventos `scheduled_recheck` y `scheduled_probe` incluyen actor y UUID de ejecución.
- La tabla de ejecuciones admite completar su resultado. No se presenta como
  almacenamiento inmutable; los abonos y evidencias de transferencia conservan
  sus restricciones existentes de actualización y eliminación.

La periodicidad usa [GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onschedule);
puede sufrir retrasos y no constituye un SLA. El cliente admite arranque en frío
de [Render Free](https://render.com/docs/free#spinning-down-on-idle), sin pretender
mantener el servicio siempre activo.

## Despliegue y activación

1. Publicar el commit y desplegar en Render. El arranque aplica `0024_flow_recheck_runs`.
   `FLOW_RECHECK_JOB_ENABLED` permanece desactivado por defecto.
2. Ejecutar manualmente el workflow «Reconsulta automática de Flow» en modo
   `simulation` y luego `probe`. Debe verificar la referencia Sandbox existente
   sin nuevos abonos. Un resultado sin referencia requiere otro ensayo posterior.
3. En Render, añadir `FLOW_RECHECK_JOB_ENABLED=true` y aplicar la configuración.
4. En las variables del repositorio GitHub, añadir
   `FLOW_RECHECK_SCHEDULE_ENABLED=true`. Reutiliza el secreto `MONTHLY_JOB_SECRET`
   existente; no hay que copiar claves nuevas. Ejecutar manualmente `apply`.
5. Observar una ejecución de evento `schedule` antes de afirmar que el ciclo
   periódico quedó comprobado. No se ha ensayado todavía un pendiente Sandbox
   real recuperado por esta tarea; esa transición sí está cubierta en aislamiento.

Para detener la periodicidad, poner la variable GitHub en `false`. Para impedir
nuevas ejecuciones `apply`, desactivar también la bandera de Render. Las consultas
manuales y los callbacks mantienen su configuración independiente.
