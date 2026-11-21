# HU04 — Registro, corrección e historial autorizado

## Decisiones del MVP

RC01 / DEC-ENT-02: la matrícula debe estar habilitada y la alumna pertenecer al
grupo en el inicio programado del entrenamiento. No se sustituye ese instante
por el estado actual. La asignación de la docente debe estar vigente al operar.

**CA04.12, aprobada por Pierre:** cualquier docente actualmente autorizada para
el grupo, incluida una reemplazante vigente, puede corregir una marca de otra
docente. No se exige autoría original. Súper Admin y apoderados solo consultan.
Esta decisión del prototipo no se atribuye a una aprobación expresa del club
ni cambia las reglas de autoría de evaluaciones de HU05.

Se conserva la ventana base del prototipo: registro inicial desde el inicio
programado hasta dos horas después del término, con límite incluido. La ventana
no se presenta como política confirmada del club. Las correcciones posteriores
exigen siempre motivo y autorización vigente; no se inventa un límite de días.

## Registro íntegro

`GET/POST /api/entrenamientos/<uuid>/asistencia/` ofrece la lista y su confirmación.
Antes de confirmar, las marcas son pendientes: **sin marca no es ausente**.
Se exige resolver la lista completa con `present` o `absent`, sin duplicar,
agregar u omitir alumnas. Un HMAC de la lista elegible, junto con la revisión
de clase, impide confirmar silenciosamente una selección desactualizada.

Una transacción crea `AttendanceSubmission`, una marca UUID por alumna/clase,
pruebas de matrícula/pertenencia y auditorías. La clase conserva hora de
confirmación y bloquea cancelación. Confirmación y cancelación comparten el
bloqueo de clase: no pueden terminar ambas como exitosas. Una clase cancelada
no genera marcas ni ausencias. Una lista sin elegibles requiere revisión, no
una confirmación vacía.

Los recibos UUID/HMAC comparten el espacio de comandos de entrenamientos:
reintentos exactos no duplican ni restauran valores antiguos; contenido distinto
o reutilización para otra acción devuelve conflicto. Autor y fechas proceden
del servidor, no del dispositivo.

## Corrección y consulta

`POST /api/asistencias/<uuid>/corregir/` exige estado distinto, motivo y revisión
vigente de la marca. Conserva la autora inicial y registra quién actualizó el
valor, anterior/nuevo, fecha efectiva y fecha de registro. Dos docentes que
parten de la misma revisión obtienen un éxito y un conflicto, sin sobrescritura
silenciosa. Un fallo de auditoría revierte también el cambio de estado.

`GET /api/asistencias/<uuid>/historial/` pagina cambios de la marca autorizada.
Súper Admin supervisa todas; docentes necesitan asignación vigente a ese grupo;
apoderados reciben solo las marcas de sus alumnas actualmente autorizadas.
La razón interna de corrección se limita a Administración/docentes. Este
historial específico no concede acceso a la auditoría administrativa general.
El actor administrativo visible mantiene la etiqueta «Administración».

Flutter distingue registro inicial, última actualización e historial. Los
controles de escritura dependen de la respuesta autorizada; Django vuelve a
validar permisos en cada operación. Un conflicto exige recargar y un fallo no
se presenta como lista vacía ni como corrección exitosa. Los reintentos tras
resultado incierto conservan el contenido y UUID del envío en memoria.

## Justificaciones: contrato y límite actual

La aplicabilidad se calcula desde el estado actual de la marca: Ausente admite
justificación de ausencia; Presente no. Cambiar Ausente→Presente actualiza esa
propiedad inmediatamente; el historial conserva ambos valores y la transición
de aplicabilidad. Volver a Ausente la hace aplicable sin eliminar la historia.

**HU08 aún no aporta entidades ni interfaces de justificaciones asociadas.** Sus
vínculos futuros deberán consultar `AttendanceRecord.justification_applicable`
y no mantener una bandera desactualizada ni borrar sus propios registros.
Las pruebas verifican el cambio de aplicabilidad y preservación de la historia
de asistencia; no se afirma haber conciliado justificativos reales inexistentes.

## Verificación

Pasaron 47 pruebas enfocadas de backend: 20 nuevas de asistencia y regresión de
entrenamientos/períodos. Incluyen confirmación íntegra, RC01, ventanas, IDOR,
roles, reemplazo vigente, revisión, justificaciones derivadas, reintentos,
rollback y carreras entre docentes o con cancelación. La concurrencia detectó
un bloqueo al bloquear también autoras relacionadas; se corrigió limitando el
bloqueo a la marca y se repitió la suite completa enfocada sin fallos ni saltos.
Se usó PostgreSQL temporal y la base local de la app quedó intacta.

`club.0015_attendance` pasó el ensayo en rama temporal de Neon, conservando
fichas, datos de contacto, matrículas, tutelas, períodos, clases y cuatro avisos.
Las tablas de asistencia empezaron vacías. Se verificaron las escrituras del rol
operativo, historial y unicidad alumna/clase con rollback de los datos ficticios.
La base de producción no se modificó durante el ensayo.

La aplicación y la suite de 63 pruebas de widget compilan. Pierre ejecutó la
suite nativa e informó «63 all tests passed».

Tras desplegar `cfabaad`, se comprobaron migración, privilegios, conservación
de datos y salud HTTPS. Pierre confirmó el rechazo de una lista incompleta,
confirmación íntegra por Natalia, corrección de Emilia Ausente→Presente e
historial. Después confirmó la corrección Presente→Ausente por Fernanda con
reemplazo vigente, consulta limitada de Camila y supervisión sin escritura del
Súper Admin. SQL corroboró que Natalia sigue siendo la autora original y que
la corrección de Fernanda permanece en la historia.

El reemplazo de prueba de Fernanda en Grupo Mañana se revocó al finalizar,
conservando sus otras asignaciones y la marca de asistencia. Una consulta
posterior con su cuenta recibió 403 para esa asistencia. Las sesiones usadas
por la comprobación automática se cerraron. No se generó APK de distribución
ni se modificaron los informes 1/2. HU04 conserva otros pendientes de
integración y métricas; no se declara cerrada en su totalidad.
