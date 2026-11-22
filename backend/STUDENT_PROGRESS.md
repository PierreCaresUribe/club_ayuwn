# HU07 — Progreso y asistencia por alumna

El bloque añade consulta individual de asistencia por período y resumen
reproducible. La misma pantalla enlaza evaluaciones e historial de categoría
ya implementados. No crea ni modifica notas, marcas, matrícula, grupos o
categorías. Los informes 1 y 2 permanecen intactos.

## Alcance y autorización

`GET /api/alumnas/<id>/progreso/` requiere sesión válida y acceso actual a la
alumna. Apoderados necesitan tutela vigente con `can_view`; docentes necesitan
asignación vigente al grupo actual y solo reciben clases de grupos actualmente
autorizados para esa docente. Administración consulta según su acceso existente.
El resumen docente declara expresamente ese alcance; no se presenta como un
resumen completo de grupos a los que ya no tiene permiso.

La pertenencia y matrícula habilitada se verifican en el inicio programado de
cada clase (DEC-ENT-02/RC01), usando sus intervalos y cambios efectivos. Una
marca confirmada conserva su evidencia histórica de elegibilidad. Trasladar
después del inicio no elimina esa asistencia; ingresar después no inventa
participación en una clase anterior. Revocar tutela/asignación corta nuevas
consultas autorizadas, sin borrar la historia. El acceso tras retiro mantiene
las restricciones existentes; no resuelve el procedimiento pendiente de
autorización formal de la directiva.

Solo se devuelve la ficha mínima de la alumna seleccionada, grupos, fechas y
estados pertinentes. No se expone el resto de alumnas, datos de contacto,
RUN ni motivos internos. Cambiar IDs no concede acceso. Las consultas son de
solo lectura y las respuestas llevan `no-store`.

## Período y cálculo

El período predeterminado son los últimos 30 días calendario, incluido el día
actual de Santiago según el servidor. Se puede elegir este mes o un intervalo
de hasta 366 días. Es un límite técnico de consulta, no una política del club.
Los límites de día usan la zona del club. No se utiliza el reloj del celular
para fechar registros ni decidir si una clase ya comenzó.

Porcentaje = presentes / (presentes + ausentes) × 100, redondeado a un decimal.
Incluye solo marcas confirmadas de clases iniciadas y no canceladas, dentro
del período y alcance autorizados. El numerador y denominador son visibles.
Con denominador cero se muestra «Sin porcentaje», sin afirmar 0 % ni ausencia.

Se muestran por separado y se excluyen del porcentaje:

- Sin confirmar: no se inventa una ausencia por falta de marca.
- Canceladas: no generan asistencia ni recuperación automática.
- Programadas: todavía no comienzan según el servidor.
- Requieren revisión: clase confirmada sin marca individual u otra
  inconsistencia. Se pide revisión, sin clasificarla como ausencia.

Las clases para las que no existe elegibilidad ni marca histórica de esa
alumna no se incluyen ni se cuentan como ausencias. No se filtra información
de clases ajenas mediante contadores. Cancelada prevalece sobre programada.
Una corrección actualiza el resultado consultado y conserva su historial.

La consulta SQL obtiene filas paginadas y contadores del período mediante
funciones de ventana en una sola instantánea. El porcentaje no usa solo las
20 filas visibles ni mezcla una corrección entre dos consultas del resumen.
Las páginas posteriores conservan el mismo alcance y fórmula; si cambian
datos entre solicitudes, cada nueva página refleja su propia consulta actual.

## Flutter y límites

«Progreso y asistencia» aparece en las opciones de cada alumna. Muestra grupo
y categoría actuales, enlaces de evaluaciones/categorías, período, resumen,
última consulta con fecha de servidor e historial de clases. Abrir una clase
consulta de nuevo la asistencia y sus permisos; no usa un detalle guardado
en la lista. Las facultades de escritura ya existentes en las páginas de
destino siguen controladas por Django; este endpoint nuevo solo consulta.

Actualizar, cambiar período o volver desde una página relacionada revalida
la información. Al comenzar la consulta se retiran los datos anteriores.
Errores y denegaciones no se muestran como una lista vacía ni conservan un
porcentaje anterior como si fuera actual. Una sesión vencida propaga el cierre
al flujo existente. La paginación usa el host configurado, sin seguir URLs
arbitrarias recibidas en `next`.

No hay caché sensible persistente ni escritura sin conexión. Una vista ya
recibida en memoria no implica revocación remota instantánea estando totalmente
desconectada; la fecha visible informa cuándo se consultó. No se afirma
cumplimiento de cifrado/SQLCipher ni se implementa acceso offline de 24 horas.

HU08 aún no aporta avisos de ausencia/justificaciones asociados. Este bloque
no inventa su estado ni transforma una ausencia en presencia por justificativo.
No calcula promedios deportivos, no emite alarmas físicas ni notificaciones
push. HU07 conserva pendientes de integración y no se declara cerrada.

## Evidencia

Pasaron 45 pruebas enfocadas de backend en PostgreSQL temporal, sin saltos:
15 de progreso, 20 de asistencia y 10 de períodos de grupo. Comprueban
denominadores/exclusiones, cero sin datos, revisión de marcas faltantes,
elegibilidad temporal, traslado, tutela/rol, IDOR, fechas de Santiago,
paginación, lectura sin escrituras y máximo de cuatro consultas sin N+1.
Se conservaron intactos los datos de la base local de la aplicación.

La aplicación y la suite de 86 pruebas de widget compilan. Las ocho pruebas
nuevas comprueban resumen, ausencia de porcentaje sin marcas, alcance docente,
filtro con fecha del servidor, paginación global, limpieza por error/sesión,
enlaces existentes revalidados y denegación al abrir una clase.
Pierre ejecutó la suite nativa y confirmó las 86 pruebas aprobadas.
Tras desplegar `c282c12`, salud HTTPS respondió 200 y la ruta nueva rechazó
el acceso anónimo con 401 y `no-store`. Las consultas con administración,
docente y apoderada respondieron 200; una alumna ajena a Camila recibió 403.
Los contadores confirmados coincidieron con una consulta SQL independiente
de solo lectura. No se alteraron datos deportivos/administrativos y se
cerraron las sesiones creadas por esa comprobación.

Pierre confirmó en el emulador con Camila la consulta de Emilia: una presente,
cero ausentes, una cancelada y 100 % sobre una clase confirmada, excluyendo
la cancelada. También confirmó el filtro «Este mes» y los enlaces de
evaluaciones e historial de categoría. Las comprobaciones de otros roles
en este despliegue se hicieron por API; no se atribuyen a una prueba manual.
La etiqueta `mvp-progreso-asistencia-verificado-v1` identifica este bloque.

No hay cambios de modelos ni migraciones nuevas en este bloque. No se necesitó
otra rama de Neon ni alterar la base remota para preparar la consulta.
