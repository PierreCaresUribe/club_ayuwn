# Protección de evidencias para el rol operativo

`audit_permissions.py` identifica 31 tablas de cambios, eventos, comprobaciones,
solicitudes idempotentes y lecturas. El rol que ejecuta Django puede consultarlas
y añadir registros, pero no actualizarlos, borrarlos ni truncarlos. La preparación
de Render retira también permisos heredados de PUBLIC y antiguos permisos por
columna. El arranque verifica los permisos efectivos y falla si conserva una
autorización incompatible. El registro de migraciones queda solo para lectura.

Los estados operativos que sí cambian (usuarios, matrículas, marcas actuales,
evaluaciones, órdenes Flow y reintentos de notificaciones) conservan los permisos
necesarios. Sus evidencias de cambio se guardan en las tablas protegidas.

## Períodos de grupo

El rol operativo puede insertar períodos y actualizar únicamente `ends_at`,
`closed_by_id` y `end_reason`. La migración `0031_group_period_close_only` añade
un trigger: solo admite el primer cierre completo de un período abierto, sin
cambiar sus datos originales. Un período cerrado no admite otro cierre ni la
reescritura del motivo. Los permisos de borrado y truncado están retirados.

El trigger usa SECURITY INVOKER y search_path fijo. El propietario del esquema
mantiene autoridad explícita de mantenimiento/migraciones; el rol operativo no
es propietario ni pertenece a otros roles. No se almacenan claves en la función.

## Bloqueos y devoluciones

Registrar una devolución no intenta bloquear PaymentCredit con SELECT FOR
UPDATE: ese registro no cambia y está protegido contra UPDATE. La operación
conserva el bloqueo financiero compartido, los bloqueos del usuario y la orden,
la unicidad de referencia y el control de total devuelto. PostgreSQL exige un
permiso UPDATE incluso para bloqueos de fila que no cambian sus datos:
https://www.postgresql.org/docs/18/sql-select.html

## Verificación y límites

La comprobación aislada utiliza un login PostgreSQL restringido, con pruebas de
UPDATE/DELETE/TRUNCATE denegados, permisos PUBLIC/columna contaminados y reparados,
registro/repetición de devolución, asistencia, evaluaciones y traslado con cierre.
Los servicios externos se sustituyen por respuestas sintéticas; no mueve dinero.

Esto protege contra la reescritura mediante el login operativo. No es una firma
criptográfica ni un archivo WORM: un propietario de base conserva privilegios y
una aplicación comprometida podría intentar insertar nuevas evidencias falsas.
La autenticidad, supervisión y conservación externa siguen requiriendo controles
operativos y respaldos independientes.
