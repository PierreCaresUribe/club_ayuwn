# Emisión programada de mensualidades ordinarias — HU09

Estado inicial: **preparada, desactivada**. No hay pagos automáticos ni conexión a Flow.

Verificación de este bloque: **49 pruebas, sin omisiones**, en PostgreSQL temporal
aislado (18 de tarea/cliente, 25 de mensualidades y 6 de consulta unificada).
Incluyen firmas, caducidad, HTTPS, permisos, repetición, concurrencia, cambio de
mes en Santiago, simulación sin deudas y rollback. `manage.py check` correcto.
La base local de la aplicación quedó intacta. Sin migraciones ni cambios Flutter.
La ejecución real de GitHub → Render y su activación siguen pendientes.

## Funcionamiento

GitHub Actions llama por HTTPS a `POST /api/jobs/mensualidades/` a las 07:23 UTC,
una vez al día, y permite una ejecución manual. El servidor elige el mes actual
de Santiago; el cliente solo puede pedir `simulation` o `apply`. No admite escoger
otro mes, responsable, alumna, monto ni vencimiento.

Se comparte el servicio del comando `emit_monthly_charges`. Solo se emiten las
mensualidades ordinarias faltantes y elegibles según las reglas existentes:
tarifa del mes, prioridad individual sobre grupo, beca de $0, pertenencia histórica
y matrícula habilitada. Un ingreso parcial requiere cobro extraordinario manual.
Falta de tarifa, historial ambiguo o suspensión requieren revisión; no se inventan
importes ni se heredan precios de otro mes. No se recuperan meses anteriores.
Si se configura una tarifa tarde, la siguiente ejecución podrá emitir el mes actual
y aplicará la regla vigente de vencimiento (día configurado, o cinco días desde
la emisión tardía). Cambiar una tarifa no modifica deuda ya emitida.

La respuesta contiene contadores `issued`, `eligible`, `existing`, `review` y
`failed`; `review` exige revisión administrativa y no significa emisión completa.
No incluye nombres, motivos ni claves. Las filas emitidas conservan al Súper Admin
responsable, su evento de auditoría y `snapshot.issuance_origin=scheduled`.
El historial de GitHub identifica la ejecución; las simulaciones solo quedan allí,
sin crear deuda o un evento de emisión ficticio.

## Controles

- Clave HMAC independiente de Django/JWT, mínimo 32 bytes. Firma de método,
  ruta, versión, timestamp y cuerpo exacto; tolerancia de cinco minutos.
- Una sesión normal (incluso de administración) no autoriza esta ruta. HTTPS
  obligatorio. La clave de tarea no autoriza ninguna otra API.
- Reintentos firmados nuevos, unicidad alumna/mes, recibos deterministas y
  bloqueo transaccional de ejecuciones simultáneas. Una captura de la solicitud
  durante su ventana de cinco minutos solo permite repetir la misma operación
  idempotente; no sustituye al cifrado HTTPS ni exige almacenar el secreto en Flutter.
- Las emisiones, cambios de tarifas y previsualizaciones mantienen el bloqueo
  financiero existente. Una excepción inesperada revierte la transacción del job.
- El cliente verifica TLS, usa URL fija, rechaza redirecciones y no registra
  cabeceras, claves, contraseñas ni respuestas privadas.
- GitHub solo recibe la clave de esta capacidad: nunca `DATABASE_URL`, credenciales
  de migración, JWT ni contraseña de `admin_demo`. Checkout fijado a un commit;
  token de GitHub de solo lectura y sin persistir credenciales.

## Activación, en este orden

1. Publicar el commit y desplegarlo en Render. No cambia el esquema ni el arranque.
2. Generar una clave nueva y configurarla **privadamente** en ambos servicios.
   Render: `MONTHLY_JOB_SECRET`, `MONTHLY_JOB_ACTOR=admin_demo`,
   `MONTHLY_JOB_START_MONTH=2026-11`, `MONTHLY_JOB_DUE_DAY=5`,
   `MONTHLY_JOB_ENABLED=false`. El mes mostrado corresponde a esta preparación;
   si la activación se pospone, elegir explícitamente su mes inicial.
   GitHub → Settings → Secrets and variables → Actions → Secrets:
   `MONTHLY_JOB_SECRET` con exactamente la misma clave.
3. GitHub → Actions → Emisión de mensualidades → Run workflow → `simulation`.
   Revisar el mes y los contadores: `issued=0`. No mostrar/copiar la clave al chat.
4. Tras revisar la simulación, cambiar Render `MONTHLY_JOB_ENABLED=true`, esperar
   su reinicio y ejecutar manualmente `apply`. Verificar las mensualidades en la
   aplicación; repetir `apply` debe dar `issued=0` para las ya emitidas.
5. Solo después, en GitHub → Actions → Variables, crear
   `MONTHLY_JOB_SCHEDULE_ENABLED=true`. Esto habilita la programación diaria.

Para detenerla, quitar/cambiar esa variable y poner `MONTHLY_JOB_ENABLED=false`
en Render. Para revocar una clave expuesta, rotarla en ambos servicios. Desactivar
la tarea no elimina ni modifica cobros existentes.

## Límites de la demostración gratuita

GitHub no garantiza ejecución puntual y puede desactivar la programación de un
repositorio público tras 60 días sin actividad. Revisar Actions durante la demo.
Render Free puede tardar en despertar; el cliente reintenta tres veces con espera
limitada. Si una ejecución falla, revisar sus contadores y repetir: no inferir que
el pago ocurrió ni recalcular cobros existentes. La aplicación sigue permitiendo
la emisión supervisada. Este mecanismo no es un servicio productivo con SLA.

Fuentes: [programación de GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule),
[facturación de GitHub](https://docs.github.com/en/actions/concepts/billing-and-usage),
[desactivación de workflows](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows),
[cron de Render](https://render.com/docs/cronjobs).
