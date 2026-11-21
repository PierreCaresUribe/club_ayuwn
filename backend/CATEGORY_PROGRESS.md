# HU05 — Decisión docente e historial de categoría

Este bloque incorpora el cambio explícito de categoría por docente y su
historial consultable. Usa Inicio, Intermedio, Preparación y Federada, los
cuatro nombres confirmados. No asigna una categoría por promedio ni considera
«Federada» prueba de inscripción oficial. Los informes 1 y 2 no se modifican.

## Operación y permisos

`GET/POST /api/alumnas/<id>/categoria/` consulta el estado e historial paginado
o registra una decisión. Solo una docente activa y con asignación vigente al
grupo actual puede cambiar la categoría de una alumna con matrícula habilitada.
Debe elegir una categoría distinta e indicar fundamento deportivo. El servidor
aporta autora y fecha; no acepta actor, hora efectiva ni grupo desde Flutter.

La categoría inicial sigue registrándose por administración mediante el flujo
HU03 existente. Una alumna sin categoría inicial requiere ese registro previo.
Administración conserva la confirmación docente externa del reingreso ya
aprobada. Estos flujos no conceden al Súper Admin edición deportiva ordinaria.

El cambio modifica solo categoría y revisión de ficha. Conserva grupo,
períodos históricos de pertenencia, matrícula, tutelas y notas. La lista de
destinos contiene las categorías confirmadas; no se inventa una jerarquía,
nota de corte, plazo ni paso automático obligatorio entre ellas. La decisión
debe ser explícita y fundamentada por la docente autorizada.

Docentes reemplazantes vigentes tienen esta facultad sobre su grupo. Esto no
autoriza corregir notas ajenas: VP14 y el límite del bloque anterior de
evaluaciones permanecen intactos. Súper Admin y apoderados consultan sin
escritura. El backend aplica la restricción aunque se manipule la solicitud.

## Historia, privacidad e integridad

Se aprovecha `StudentChange`: el historial incluye los registros iniciales y
los cambios de categoría de reingresos que ya existían. No se reconstruyen
fechas ni autorías anteriores. Una confirmación de reingreso que mantuvo la
misma categoría conserva su registro original de reingreso; no se presenta
falsamente como un cambio de nivel.

La respuesta pública proyecta únicamente categoría anterior/nueva, origen,
responsable y fecha. Un actor administrativo figura como «Administración» y
un cambio docente muestra el nombre de la docente. Los registros externos de
reingreso se rotulan como tales: Administración registró la confirmación, no
se atribuye una decisión deportiva propia. No se entrega el JSON completo de
ficha ni información de contacto, RUN, tutelas o nombres de usuario.

El motivo interno se limita a administración y docentes autorizadas. Apoderados
necesitan tutela vigente con facultad de consulta y acceso actual a la alumna;
docentes necesitan acceso actual a la alumna por su grupo. La historia de
categoría es de la ficha deportiva de esa alumna, independiente de los grupos
anteriores. No se concede acceso a la auditoría administrativa general.
Cada solicitud revalida relaciones; las respuestas son `no-store`.

`CategoryChangeCommand` aporta recibo UUID único por autora y HMAC de contenido.
La migración `0017_category_change_commands` añade esa tabla sin modificar
filas existentes. Los cambios usan una transacción y bloqueo de ficha; un fallo
de auditoría/recibo revierte el cambio. Una revisión antigua recibe conflicto
y dos docentes concurrentes no sobrescriben silenciosamente sus decisiones.
Repetir un envío exacto no duplica el historial ni restaura categorías antiguas.
No hay endpoints de borrado o edición del historial.

Flutter añade «Categoría e historial» a las opciones de cada alumna. La docente
elige destino y fundamento; administración y apoderados ven solo consulta.
Después del cambio se actualiza la lista de alumnas. Los reintentos inciertos
conservan UUID y contenido en memoria al volver y reabrir el formulario.
Los errores/denegaciones retiran datos anteriores y no se muestran como éxito.
Una sesión vencida vuelve al flujo existente de cierre de sesión. No se
crea caché sensible persistente ni APK de distribución.

## Verificación de este bloque

Pasaron 50 pruebas enfocadas de backend en PostgreSQL temporal, sin saltos:
16 nuevas, 18 de categoría inicial y 16 de evaluaciones. Comprueban motivos,
rol/grupo vigente, tutela, IDOR, datos privados, revisión, idempotencia,
conservación de grupo/notas, rollback y concurrencia con conexiones separadas.
La base local de la aplicación quedó intacta.

La migración pasó en `br-snowy-voice-bdbn8syx`, reutilizando la rama temporal
existente de ensayo. Se conservaron fichas, categorías, matrículas, grupos,
notas, asistencia, avisos y auditorías presentes en esa copia. Se comprobaron
escrituras del rol operativo y rechazo de recibos duplicados, con rollback
de los datos de prueba. Las huellas de producción no cambiaron y allí no se
aplicó aún `0017_category_change_commands`. No se crearon ramas adicionales.

La aplicación y la suite de 78 pruebas de widget compilan. Las siete pruebas
nuevas cubren consulta, validación y envío mínimo, conflicto, reintento
incierto, denegación/expiración, categoría inicial pendiente y paginación
restringida al host configurado. Pierre ejecutó la suite nativa y confirmó
las 78 pruebas aprobadas.

Después del despliegue de `4a40fb7` se verificaron en producción la migración
`0017_category_change_commands`, permisos y secuencia del rol operativo,
unicidad del recibo y salud HTTPS 200. La ruta nueva rechazó el acceso anónimo
con 401 y `no-store`. Se conservaron nueve UUID de alumnas, cinco marcas de
asistencia y la evaluación existente. La comprobación fue de solo lectura.

Durante el despliegue, Render llegó a mostrar Live mientras la ruta nueva
respondía 404 y faltaba la migración en la base correcta. Tras reiniciar no
se confirmó el cambio; después de «Clear build cache & deploy» se verificaron
la migración y la ruta. No se determinó la causa exacta. El indicador Live
por sí solo no sustituye la comprobación funcional de una nueva versión.

Pierre confirmó con Natalia el cambio Intermedio→Preparación de Emilia,
motivo e historial, conservando Grupo Mañana y la evaluación 6,0. También
confirmó consulta sin modificación con Camila y administración, motivo
visible para administración y etiqueta «Administración» en los registros
administrativos. Las pruebas de backend verifican denegaciones ante llamadas
directas; la comprobación manual de botones no las sustituye.

La etiqueta `mvp-categorias-docentes-verificado-v1` identifica este bloque
comprobado y conserva los puntos anteriores, sin declarar cerradas todas
las historias del MVP.

Este bloque no implementa escalas cualitativas, corrección de nota ajena,
promedios, pagos ni notificaciones push. No declara cerrado todo el MVP ni
toda la consulta de progreso HU07.
