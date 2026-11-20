# Matrícula inicial — primer incremento de HU03

La ficha permanente y sus matrículas son registros diferentes. `Student.public_id`
es un UUID único, generado en el servidor y estable; se conserva la clave interna
numérica para no romper referencias y clientes existentes. El UUID no detecta
que una misma persona haya sido registrada dos veces.

`Enrollment` identifica un período con UUID, alumna, estado y fechas. La base
rechaza dos matrículas no finalizadas de una misma alumna. Admite los estados
confirmados habilitada/suspendida/finalizada y exige fechas coherentes; aún no
hay comandos para suspender, retirar ni reincorporar. No se suspende por deuda.

Las altas nuevas crean ficha, categoría inicial, tutela principal, matrícula
habilitada, auditorías y recibo idempotente en la misma transacción. Un fallo
revierte todo. Repetir el envío no crea otra matrícula. El cliente no puede
enviar estado, fechas, autor ni UUID permanente. La ficha muestra estado y fecha
de inicio de la matrícula, calculada y formateada en el backend.

`EnrollmentChange` guarda estado anterior/nuevo, instante efectivo, fecha de
registro, motivo, origen y responsable. Las altas ordinarias requieren actor;
las inicializaciones técnicas se identifican como sistema sin atribuirlas a
una persona. No existe API de edición o borrado de estos eventos. Este
incremento no afirma que toda la auditoría del sistema sea inmutable en SQL.

## Migración y conservación

`club.0009_initial_enrollment` asigna UUID distintos a las fichas existentes y
crea una matrícula habilitada y un evento de inicialización por ficha. La fecha
es la de inicialización técnica, no una fecha histórica de ingreso inventada.
Se conservan categoría, nombre, grupos, tutelas y avisos. El UUID tiene valor
predeterminado también en PostgreSQL para compatibilidad con inserciones que
omitan el campo. El paso de datos no tiene reversión automática: no debe
deshacerse borrando matrículas o identificadores permanentes.

La migración no desactiva cuentas ni revoca vínculos. Los filtros de consulta
por docente/grupo y apoderada/tutela siguen vigentes. Antes de habilitar retiro,
suspensión o reingreso se implementarán conjuntamente sus efectos de acceso,
revalidación de tutelas y conservación del historial, según los pendientes de
HU03. Este incremento no cierra todavía la historia completa.

## Verificación

Pasaron 70 pruebas enfocadas en matrícula, alta, categoría, carga ficticia y
permisos de avisos: incluyen 11 nuevas de matrícula, unicidad concurrente y
rollback del alta completa ante fallo de auditoría. La base local de la app
permaneció igual. Pierre ejecutó las pruebas de Flutter e informó «all tests
passed» tras el comando de la suite de 25 pruebas. La comprobación manual en
Render sigue pendiente. No se generó APK de distribución ni se modificaron los
informes académicos.

El ensayo en una rama temporal de Neon conservó las nueve alumnas, sus
categorías y los tres avisos. Generó nueve UUID diferentes, nueve matrículas
habilitadas y nueve eventos técnicos. La base de demostración quedó igual;
la migración no se aplicó allí durante el ensayo.
