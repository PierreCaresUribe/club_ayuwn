# HU03 — Períodos de pertenencia a grupos

`Student.current_group` sigue siendo la referencia del grupo actual.
`StudentGroupPeriod` conserva por separado los períodos de pertenencia de cada
alumna y su matrícula: grupo, inicio, cierre, responsables, motivos y origen.
No cambia categoría deportiva, matrícula ni facultades de las tutelas.

## Escrituras atómicas

- Alta: abre un período en el mismo instante que la matrícula inicial.
- Traslado: cierra el período anterior y abre el siguiente en un único instante
  del servidor, con el motivo obligatorio ya existente. La revisión de ficha y
  el bloqueo de la alumna evitan modificar desde una selección desactualizada.
- Retiro: cierra el período de grupo con el instante efectivo de finalización
  de matrícula y conserva la ficha y los períodos anteriores.
- Reingreso: abre otro período asociado a la matrícula nueva, sin restaurar el
  anterior ni sus tutelas. Los reintentos conservan los recibos existentes.

Un fallo de auditoría revierte también los cambios de períodos. Si falta un
período esperado, su grupo/matrícula es incompatible o el reloj del servidor
retrocede respecto del período, la operación se detiene con conflicto.
El cliente no elige las fechas efectivas ni la cuenta responsable.

Los intervalos usan inicio incluido y fin excluido: `[inicio, fin)`. Al cambiar
en el instante T, el período anterior termina en T y el siguiente empieza en T.
Dos operaciones con exactamente el mismo instante pueden producir un período
vacío, que no concede pertenencia histórica en ningún instante.

La base protege un único período abierto por alumna, fechas ordenadas, motivos,
responsables y ausencia de superposición, también entre períodos cerrados.
La exclusión GiST usa dos rangos incorporados: un `int8range` unitario del ID de
alumna y un `tstzrange` temporal. No instala extensiones ni requiere `btree_gist`.
Es una elección técnica comprobada en PostgreSQL, a partir de sus operadores
de [rangos y exclusión](https://www.postgresql.org/docs/18/rangetypes.html#RANGETYPES-CONSTRAINT)
y del soporte de [restricciones de Django 5.2](https://docs.djangoproject.com/en/5.2/ref/contrib/postgres/constraints/).

## Migración y consulta

`club.0013_student_group_periods` crea una instantánea del grupo guardado para
cada matrícula no finalizada con grupo. El inicio es la inicialización técnica
(o el inicio de matrícula si aún fuera futuro), nunca una fecha histórica
inferida. No reconstruye intervalos previos a partir de datos incompletos ni
borra los eventos de traslado ya existentes. No altera fichas, UUID, datos de
contacto, matrículas, tutelas, categorías, confirmaciones ni avisos.
El paso de inicialización no admite reversión automática que elimine historia.

`GET /api/alumnas/<id>/periodos-grupo/` ofrece consulta paginada de solo lectura
para Administración activa, con `no-store`; docentes, apoderadas y solicitudes
anónimas no obtienen este historial. Flutter lo abre desde «Períodos en grupos»
en las opciones de la alumna y usa las fechas formateadas por el servidor.
Un error o una denegación al recargar retira los datos anteriores de la pantalla;
la expiración devuelve la señal de cierre de sesión al flujo existente.

Se conserva la decisión de presentación: si se autoriza en el futuro una vista
para otros perfiles, el actor administrativo visible será «Administración» y
la auditoría interna conservará la cuenta real. Este incremento no concede ese
acceso a otros perfiles.

## Verificación y pendientes

Pasaron 132 pruebas enfocadas de backend, incluidas diez nuevas de períodos,
concurrencia, rechazo de superposiciones, límites adyacentes, rollback, reingreso,
retiro, permisos e inicialización sin fechas inventadas. La aplicación local
quedó sin cambios y el PostgreSQL temporal de pruebas se retiró al finalizar.
La suite de 46 pruebas de widget compila. Pierre ejecutó la suite nativa e
informó «46 all tests passed».

El ensayo de migración en una rama temporal de Neon pasó: creó nueve
instantáneas técnicas, conservó fichas y datos de contacto, matrículas, tutelas,
categorías, confirmación de reingreso y tres avisos. El rol operativo pudo
cerrar y abrir períodos, y PostgreSQL rechazó un período cerrado superpuesto.
Se revirtieron esas escrituras de prueba. Las huellas de producción quedaron
iguales; allí no se aplicó la migración durante el ensayo.

Tras desplegar `25b95a0`, la consulta SQL de solo lectura confirmó la migración,
nueve períodos iniciales y conservación de identidades, matrículas y datos de
ficha. Pierre comprobó después el traslado de Emilia de Tarde a Mañana. Su
captura muestra el período anterior cerrado y el nuevo vigente, ambos con
límite visible `21/11/2026 00:10:09`, responsable y motivo «prueba de periodos».
La inicialización técnica anterior permanece identificada como tal. Esta es
evidencia manual con Súper Admin; no se atribuye una prueba manual con otros
roles ni un nuevo retiro/reingreso a esa captura.

Pierre resolvió RC01 mediante DEC-ENT-02: la elegibilidad de asistencia utiliza
la matrícula habilitada y el grupo en el inicio programado del entrenamiento.
`TRAINING_SESSIONS.md` registra esa decisión del prototipo y la corrección del
identificador (VP03 de REQUISITOS4 es recuperación de acceso). `membership_at()`
consulta el instante indicado por quien lo llama y no concede permisos docentes.
La suspensión por causas distintas de deuda y el procedimiento de directiva
para consultar historia de alumnas retiradas siguen pendientes. HU03 no se
declara cerrada en su totalidad.
