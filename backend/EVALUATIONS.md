# HU05 — Evaluaciones numéricas y corrección propia

Este bloque implementa tres funciones: registrar una evaluación, corregir una
nota propia con motivo y consultar notas e historial bajo autorización. La
escala 1,0–7,0 con hasta un decimal procede de la base elegida para el MVP en
`REQUISITOS.md` v0.5; no es una ratificación institucional de una escala futura.
Los informes 1 y 2 permanecen intactos.

## Datos y permisos

Cada evaluación conserva UUID, alumna, matrícula y grupo al registrar, fecha
de evaluación declarada, criterio, nota, autora y fechas de servidor. La fecha
de evaluación no puede ser futura respecto del día del club en Santiago. Esa
fecha declarada no sustituye la fecha y hora de registro: alterar el reloj del
celular no altera las fechas de auditoría.

Solo una docente activa, asignada actualmente al grupo de la alumna, puede
registrar una nota; se exige matrícula habilitada y revisión vigente de ficha.
No se modifica categoría ni grupo y no se genera ascenso por promedio.

La autora puede corregir únicamente la nota, con asignación vigente tanto al
grupo original como al grupo actual de la alumna. La ficha debe seguir
autorizada. Criterio, fecha declarada, matrícula, grupo y autora originales se
conservan. Otra docente, aun reemplazante, no corrige esa nota. VP14 permanece
pendiente: la autorización de corrección ajena aprobada para **asistencia**
(CA04.12) no se extiende a evaluaciones. Súper Admin y apoderados no escriben.

Administración consulta las evaluaciones y auditorías. Una apoderada necesita
tutela vigente con facultad de consulta y una matrícula no finalizada de la
alumna; solo recibe notas de sus alumnas autorizadas. La docente necesita acceso
actual a la alumna y asignación vigente al grupo donde se registró cada nota.
Transferir una alumna no concede automáticamente acceso a notas de otro grupo.
Todos los endpoints, incluido historial, vuelven a comprobar relaciones.

El historial específico muestra valor anterior/nuevo, docente y fecha. El
motivo interno se limita a docentes autorizadas y administración. No concede
acceso a la bitácora administrativa general ni expone RUN, nacimiento,
teléfono, nombres de usuario o credenciales. Las respuestas llevan `no-store`.

## Integridad y API

- `GET/POST /api/alumnas/<id>/evaluaciones/`: consulta paginada o registro.
- `GET /api/evaluaciones/<uuid>/`: detalle revalidado.
- `POST /api/evaluaciones/<uuid>/corregir/`: nota nueva, motivo y revisión.
- `GET /api/evaluaciones/<uuid>/historial/`: historial paginado autorizado.

La migración `club.0016_evaluations` añade tres tablas sin alterar filas
existentes. `EvaluationChange` conserva el registro inicial y cada corrección;
no hay endpoints para editar o eliminar auditorías ni para borrar notas.
Esto no equivale a auditoría inviolable ante un administrador de PostgreSQL.

Registro y corrección son transacciones: fallo de auditoría revierte la nota.
La nota se valida con Decimal y rango SQL. UUID de comando por autora y HMAC
del contenido impiden duplicados por reintentos y reutilización con otros datos.
Un reintento antiguo devuelve el estado actual, sin restaurar la nota anterior.
Dos correcciones de la misma revisión producen un éxito y un conflicto.

Flutter incorpora «Evaluaciones» en las opciones de cada alumna para los tres
roles. Oculta acciones según capacidades del servidor. La fecha inicial viene
del servidor; admite coma decimal. Un resultado incierto conserva el envío en
memoria incluso al cerrar y reabrir el formulario; no se persiste información
sensible. Un conflicto requiere recarga y un error no se anuncia como éxito.
Al actualizar se retiran primero los datos anteriores, también ante denegación.
Una sesión vencida devuelve el control al flujo de cierre de sesión existente.

## Evidencia y pendientes

Pasaron 36 pruebas enfocadas de backend en PostgreSQL temporal, sin saltos:
16 de evaluaciones y 20 de regresión de asistencia. Incluyen límites, precisión,
IDOR en lista/detalle/historial, revocación, permisos por autora, cambios de
grupo, reintentos, rollback, fecha de Santiago y dos casos concurrentes con
conexiones separadas. La base local de la aplicación quedó intacta.

La migración pasó en `br-snowy-voice-bdbn8syx`, reutilizando la rama temporal
de asistencia ante el límite de diez ramas. Se conservaron nueve fichas,
matrículas, tutelas, períodos, asignaciones, entrenamientos y avisos presentes
en esa copia. El rol operativo pudo registrar/corregir y escribir auditorías
y recibos; las pruebas se revirtieron. Rango SQL y unicidad de recibos se
comprobaron. Las huellas de producción no cambiaron y allí no se aplicó aún
la migración. Esta rama con caducidad no es un respaldo independiente.

La aplicación y la suite de 71 pruebas de widget compilan. Las ocho pruebas
nuevas cubren consulta sin escritura, registro, validación, corrección,
conflictos, reintento incierto, historial denegado y limpieza por error/sesión.
Pierre ejecutó la suite nativa e informó «71 all tests passed» y confirmó el
despliegue de `f14dab1`. Después se verificaron en producción la migración
`0016_evaluations`, permisos del rol operativo y secuencias, restricciones SQL,
nueve UUID de alumnas y cinco marcas de asistencia conservadas. Salud HTTPS
respondió 200 y el endpoint nuevo rechazó acceso anónimo con 401 y `no-store`.
Esa comprobación fue de solo lectura y no generó notas ni sesiones.

Pierre confirmó en el emulador el registro de una evaluación de Emilia por
Natalia, nota 5,5, su corrección a 6,0 con motivo y el historial anterior/nuevo.
También confirmó que Camila puede consultar esa nota e historial sin controles
de escritura y que administración consulta el historial con motivo sin poder
registrar ni corregir. Las denegaciones ante solicitudes manipuladas se
comprobaron en las pruebas de backend; la revisión manual de botones no las
sustituye. La etiqueta `mvp-evaluaciones-verificado-v1` identifica este bloque
comprobado; no declara terminada toda HU05.

Los cambios de categoría docentes quedan para el siguiente bloque HU05.
No se implementan escalas cualitativas, promedios automáticos, edición ajena,
notificaciones push ni escritura sin conexión. Este bloque no declara cerrada
HU05 ni la consulta integral de progreso HU07.
