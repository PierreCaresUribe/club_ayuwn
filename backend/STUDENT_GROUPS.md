# HU03 — Motivo del traslado de grupo

El traslado administrativo de grupo requiere un motivo explícito de hasta
300 caracteres. Es el fundamento registrado por Administración, no una
aprobación docente automática ni una validación del contenido del motivo.
La categoría deportiva es independiente y no cambia mediante esta operación.

`PATCH /api/alumnas/<id>/` admite `group_change_reason`. Solo se exige cuando
el grupo enviado es distinto del guardado, incluyendo una asignación inicial
si una ficha antigua carece de grupo. Guardar otros datos sin cambiar de grupo
no requiere ese motivo ni crea un evento de traslado.

Se conservan los controles existentes: Administración activa, matrícula no
finalizada, revisión vigente, validación de datos de ficha y transacción atómica.
Si el motivo falta o contiene solo espacios se rechaza el cambio completo.
El cliente no puede imponer responsable o fecha. Si falla la auditoría también
se revierte el cambio de grupo. Se conservan matrícula, UUID, categoría y tutelas.

El historial muestra grupo anterior, grupo nuevo, motivo, responsable e instante
del servidor. Los eventos anteriores sin motivo siguen siendo consultables;
no se les atribuye un motivo inventado. Los permisos docentes se recalculan con
el grupo actual y asignaciones vigentes, y la tutela mantiene sus facultades.

Este historial administrativo es exclusivo del Súper Admin. Decisión de Pierre:
si en el futuro se autoriza una vista para otros perfiles, las acciones de
Administración se mostrarán como «Administración», sin exponer `admin_demo` u
otro identificador de la cuenta administrativa. La auditoría interna conservará
la cuenta responsable. Esta regla de presentación no concede acceso nuevo al
historial ni elimina la trazabilidad interna.

Flutter muestra el campo del motivo al elegir un grupo distinto y lo limpia
al cambiar nuevamente la selección. Una ficha desactualizada conserva la
respuesta de conflicto existente y exige recargar antes de continuar.

Pasaron 24 pruebas de backend enfocadas: las 18 de datos de ficha y seis nuevas
de traslado. Incluyen motivo obligatorio, historial, límites de entrada,
autorización, pérdida de acceso de la docente del grupo anterior, conservación
de otras relaciones, revisión desactualizada y rollback por fallo de auditoría.
Se ejecutaron en PostgreSQL temporal y no modificaron la base local de la app.
La suite de 42 pruebas de widget compila. Pierre ejecutó la suite nativa e
informó «42 all tests passed». Tras desplegar `3735d94`, confirmó la comprobación
manual: el traslado requiere motivo, queda en el historial y conserva la categoría.

El incremento del motivo no agregó tablas ni migraciones. El siguiente
incremento `STUDENT_GROUP_PERIODS.md` agrega los intervalos históricos de
pertenencia sin superposición. La decisión posterior DEC-ENT-02 de
`TRAINING_SESSIONS.md` resuelve RC01 usando el inicio programado de la clase.
No se declara terminada HU03.
