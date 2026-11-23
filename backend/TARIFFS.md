# HU09 — Configuración mensual de tarifas

## Decisión del prototipo

Pierre aprobó tarifas de grupo y excepciones por alumna con vigencia en un
mes concreto. La excepción individual reemplaza el monto del grupo; cero
representa beca completa, no ausencia de configuración. Son decisiones del
MVP, sin atribuir aprobación institucional definitiva al club. No se modifican
los informes 1 y 2.

Este bloque configura montos e historial. Por sí mismo no emite mensualidades, genera deuda,
calcula prorrateo, decide vencimientos ni procesa pagos. El incremento de emisión
se documenta en `MONTHLY_CHARGES.md`. Tampoco suspende
matrícula, cuentas o acceso deportivo. Flow queda para un bloque posterior.

## Datos y prioridad

`MonthlyTariff` guarda UUID, mes, grupo o alumna, monto CLP entero, revisión y
fecha de actualización del servidor. El mes se almacena como su primer día;
la API recibe `YYYY-MM`. Cada grupo/alumna tiene como máximo una configuración
por mes, respaldada por restricciones SQL. Las tarifas no se arrastran
automáticamente a meses sin configuración.

El grupo tiene monto positivo. La excepción individual admite monto cero;
`NULL` representa una excepción retirada. Retirarla conserva fila, revisión e
historia y vuelve a utilizar la tarifa grupal, si existe. No crea una tarifa
grupal ni supone que falta de tarifa equivale a gratuidad. Quitar una beca es
un cambio explícito y auditado, sin borrar su historia.

La referencia individual aplica:

1. Excepción activa del mes, incluso cuando vale cero.
2. Tarifa del grupo actual para ese mismo mes.
3. Sin tarifa configurada; nunca se inventa un monto.

La referencia según grupo actual es una vista de configuración, no el cálculo
histórico de una deuda. Antes de implementar emisión habrá que resolver
grupo/matrícula aplicables, prorrateo, vencimientos y recuperación tardía. Las
mensualidades futuras deberán conservar una instantánea del monto y fuentes
aplicados: cambiar configuración no podrá modificar una deuda ya emitida.
Una beca completa no deberá producir una orden electrónica de cero pesos.
Esa emisión todavía no existe y no se presenta como integración probada.

## Permisos, cambios y auditoría

Solo Súper Admin activo puede consultar, configurar y ver historial. Docentes
y apoderados reciben denegación, incluso con facultad tutelar de pago. No se
exponen asuntos financieros en sus pantallas deportivas. La futura consulta
de deudas bajo `can_pay` será un contrato separado.

Cada escritura exige motivo, UUID de petición y revisión esperada. Tarifas y
emisión comparten un bloqueo transaccional financiero antes de bloquear usuario
y grupo/alumna. Esto serializa creación, modificaciones y emisión, incluyendo
la aparición o retirada de una excepción individual durante una emisión.
Se vuelve a comprobar el rol administrativo bajo bloqueo de usuario.
Configuración y `TariffChange` se guardan en una transacción. La auditoría
conserva actor real, antes/después, revisión, motivo y hora del servidor; el
nombre presentado es Administración. No admite edición/borrado por la API.
Esto no afirma protección criptográfica o inmutabilidad frente al propietario
de la base de datos.

La misma petición con los mismos datos no duplica cambios. Si su tarifa fue
modificada posteriormente, el recibo conserva el resultado original y la
respuesta distingue la configuración actual. Reutilizar el UUID con otros
datos, enviar una revisión antigua o un monto sin cambio genera conflicto.
Una excepción retirada mantiene revisión para evitar recreaciones inadvertidas.

JSON estricto rechaza campos desconocidos, actor/fecha/estado enviados por el
cliente, pesos fraccionados, booleanos, montos negativos y formatos de mes
inválidos. El máximo técnico es 2.147.483.647 CLP por configuración; no es una
tarifa definida por el club. Consultas y errores usan `Cache-Control: no-store`.
Listados, búsqueda de nombres e historial se paginan en grupos de veinte.

Rutas:

- `GET/POST /api/tarifas/`: lista por mes, tipo y nombre; configura un monto.
- `GET /api/tarifas/opciones/`: selector paginado de grupos/alumnas.
- `GET /api/tarifas/destino/<group|student>/<id>/`: revisión actual y referencia.
- `GET /api/tarifas/<uuid>/historial/`: cambios de esa configuración mensual.

Flutter añade Tarifas mensuales solo al menú administrativo. Permite elegir
mes, buscar, configurar grupo/excepción, registrar beca, retirar excepción y
consultar historial. La vigencia se elige dentro del formulario por mes y año,
sin pedir un día. El control del listado se identifica como filtro de consulta.
Cambiar la vigencia del formulario consulta de nuevo el monto y la revisión
de ese mes; al guardar, el listado muestra el mes guardado. Cancelar la elección
conserva los datos anteriores. Un envío incierto bloquea cambios de vigencia y
conserva cuerpo y UUID en RAM al cerrar
y reabrir el formulario; no permite reemplazarlo silenciosamente. Un conflicto
exige actualizar. Una denegación retira datos visibles y una sesión vencida
propaga el cierre de sesión. No hay persistencia sensible ni nueva APK.

## Evidencia y límites

Pasaron 50 pruebas enfocadas en PostgreSQL temporal: 22 de tarifas y 28 de
avisos de ausencia. Incluyen permisos, beca cero, retirada, prioridad, meses,
reintentos, tres casos de concurrencia, revisión, rollback de auditoría,
restricciones SQL y conservación de matrícula/ficha/facultades. No se otorgó
CREATEDB al usuario de aplicación y la base local de uso quedó intacta.

`club.0019_monthly_tariffs` pasó en la rama temporal de Neon
`br-bitter-fog-bdt9ss9a`, con vencimiento 23/11/2026 23:24:27 UTC. Se verificó
almacenamiento con el rol operativo, beca cero y restricciones, revirtiendo
los registros sintéticos. Se preservaron nueve alumnas, matrículas, tutelas,
historial deportivo y cuatro avisos de ausencia. Las huellas de producción no
cambiaron durante el ensayo. Después del despliegue informado por Pierre se
verificaron en producción la migración aplicada y los privilegios del rol
operativo mediante consultas de solo lectura. La rama temporal
no sustituye un respaldo independiente de los datos.

Pierre ejecutó y aprobó las 104 pruebas de widget del bloque inicial; ocho nuevas cubren
beca cero, cancelación, retirada, reintento incierto, conflicto, denegación,
paginación segura y expiración. Confirmó el funcionamiento del flujo
administrativo y solicitó integrar el mes en el formulario.

La revisión de interfaz `79638cd` añade dos pruebas para cambio de vigencia con
revisión correcta y cancelación sin alterar datos. La suite de 106 pruebas
compila; Pierre ejecutó las diez pruebas de tarifas actualizadas y confirmó
su aprobación. No se afirma que se ejecutara otra vez la suite completa de
106 después de este ajuste. También confirmó visualmente el formulario y el
funcionamiento administrativo de tarifas, excepciones, beca e historial.

El backend desplegado corresponde a `012cf8c`; el ajuste Flutter se probó en
el emulador y no requiere cambios de API, esquema o datos. La comprobación
manual de este bloque se realizó con Administración; las denegaciones a
docentes y apoderados están cubiertas por las pruebas automatizadas. No se
generó una nueva APK ni se declaran terminadas emisión, vencimientos o pagos.
