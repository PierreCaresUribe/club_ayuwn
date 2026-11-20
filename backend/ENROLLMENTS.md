# Matrícula inicial — primer incremento de HU03

La ficha permanente y sus matrículas son registros diferentes. `Student.public_id`
es un UUID único, generado en el servidor y estable; se conserva la clave interna
numérica para no romper referencias y clientes existentes. El UUID no detecta
que una misma persona haya sido registrada dos veces.

`Enrollment` identifica un período con UUID, alumna, estado y fechas. La base
rechaza dos matrículas no finalizadas de una misma alumna. Admite los estados
confirmados habilitada/suspendida/finalizada y exige fechas coherentes; aún no
hay comandos para suspender. El retiro se describe abajo y el reingreso en
`STUDENT_REENTRY.md`. No se suspende por deuda.

Las altas nuevas crean ficha, categoría inicial, tutela principal, matrícula
habilitada, auditorías y recibo idempotente en la misma transacción. Un fallo
revierte todo. Repetir el envío no crea otra matrícula. El cliente no puede
enviar estado, fechas, autor ni UUID permanente. La ficha muestra estado y fecha
de inicio de la matrícula, calculada y formateada en el backend.

El incremento de datos de ficha exige también nacimiento y teléfono al crear
una alumna; domicilio y RUN son opcionales, con validación y revisión de posibles
duplicados. Las fichas previas conservan sus datos faltantes sin inventarlos.
Véase `STUDENT_IDENTITY.md` para la decisión de MVP y sus límites.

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

La migración inicial no desactiva cuentas ni revoca vínculos. Los filtros de
consulta por docente/grupo y apoderada/tutela siguen vigentes. El reingreso
revalida tutelas y confirmación docente externa. La política de suspensión
sigue pendiente. Este incremento no cierra todavía toda HU03.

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

## Retiro — siguiente incremento de HU03

Administración puede ejecutar `POST /api/alumnas/<id>/retirar/` con matrícula,
revisión de ficha, UUID de solicitud y motivo obligatorio de hasta 300 caracteres.
Se revalida la cuenta activa y su rol. La transacción finaliza la matrícula con
hora del servidor, revoca tutelas vigentes o futuras pendientes y registra actor,
motivo y estados en historial. Un fallo revierte todos estos cambios.

Un reintento idéntico devuelve el mismo resultado; reutilizar la solicitud con
otros datos o intentar retirar otra vez la matrícula con una solicitud nueva
devuelve conflicto. La revisión evita retirar a partir de una ficha desactualizada.
No se borran ficha, UUID, grupo, categoría ni auditorías, y no se desactivan cuentas
que pueden seguir vinculadas a otras alumnas.

Docentes y apoderadas necesitan una matrícula no finalizada además de su relación
vigente para consultar la alumna. El retiro impide nuevas consultas de esa ficha
y su acceso a avisos de grupo cuando no queda otra relación que los autorice.
No revoca la asignación docente a todo el grupo ni los avisos generales permitidos
por el rol. No promete borrar datos ya visibles de un dispositivo sin conexión.

Administración conserva ficha e historial en lectura; no puede editar nombre,
grupo, categoría ni crear/reemplazar tutelas de una ficha retirada mediante los
comandos actuales. Se usa acceso administrativo como control técnico mientras
sigue pendiente el procedimiento formal de autorización de directiva y retención.
No hay restauración automática de tutelas; el reingreso requiere el comando
específico y la confirmación documentada en `STUDENT_REENTRY.md`.

Flutter pide confirmación y motivo, muestra estado final y conserva la solicitud
original para reintentar un resultado sin confirmación. No presenta un rechazo
como éxito. La lista administrativa distingue «Retirada» y el historial muestra
responsable, fecha y motivo.

Pasaron 86 pruebas enfocadas, incluidas 16 nuevas de retiro. La prueba simultánea
con cambio de apoderado detectó un bloqueo: se corrigió el bloqueo de la cuenta
responsable para permitir referencias FK de auditoría sin soltar la protección
de rol/estado. La repetición de la suite pasó, incluido ese caso. Pierre ejecutó
las 30 pruebas de widget e informó «30 all test passed». Tras desplegar
`f66c4ca`, confirmó el retiro funcional en el emulador y el ajuste visual del
formulario. Al ingresar como `camila.solis`, confirmó que Antonia y Martina
siguen disponibles y Emilia no aparece. No se atribuye a esta comprobación una
prueba manual con docente ni inspección SQL de los eventos de retiro.
`club.0010_enrollment_withdrawal` se ensayó en una rama temporal de Neon,
conservando nueve alumnas, sus categorías y matrículas y tres avisos. La base de
demostración no se modificó durante ese ensayo.
