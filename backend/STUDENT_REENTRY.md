# HU03 — Reingreso con confirmación docente externa

Decisión explícita de Pierre: Administración registra la confirmación recibida
de la docente fuera de la aplicación. No decide por su cuenta el nivel y no se
crea un módulo de aprobaciones docentes ni se exige una nueva prueba deportiva.

## Operación

`GET /api/alumnas/<id>/reingreso/` devuelve opciones y fecha del club para una
ficha retirada. No preselecciona tutelas o confirmaciones anteriores.
`POST` requiere solicitud UUID, revisión, matrícula anterior, apoderado, grupo,
categoría confirmada, docente, fecha de confirmación, declaración de recepción y
motivo. Ambos métodos son exclusivos de Administración activa.

La decisión vigente de `STUDENT_IDENTITY.md` incorpora revisión de nacimiento,
domicilio y RUN. El nacimiento debe estar completo antes de crear la matrícula;
domicilio y RUN pueden omitirse. No se pide teléfono de la alumna: el contacto
se gestiona en la cuenta del apoderado. No se crea otra ficha para completar
datos, y los posibles duplicados requieren revisión.

La transacción bloquea y revalida la cuenta responsable, ficha, apoderado,
grupo, docente y asignaciones. La ficha debe conservar su última matrícula
finalizada y no tener otra pendiente/habilitada/suspendida. La docente indicada
debe estar activa y asignada actualmente al grupo elegido. Esta restricción
es un control técnico de autorización; el sistema no verifica una comunicación
externa ni la convierte en una firma digital de la docente.

Se conservan la ficha, UUID y matrículas previas. Se crea otra matrícula
habilitada y una nueva tutela principal elegida por Administración con consulta
habilitada; pago y justificación quedan deshabilitados. Las tutelas anteriores
siguen revocadas y no se copian sus facultades. Cambios de grupo y categoría
confirmados quedan en el historial; no son ascensos automáticos por promedio.

Antes de completar la transacción se guarda `ReentryConfirmation` con matrícula
nueva/anterior, tutela nueva, grupo, categoría, docente (`confirmed_by`), fecha
de confirmación (`confirmation_date`), responsable (`recorded_by`), fecha de
registro (`recorded_at`) y origen fijo `external`. La confirmación es una fecha
declarada por Administración, no futura respecto del calendario del club; no
hay límite máximo de antigüedad inventado. La auditoría y el inicio de matrícula
usan siempre hora del servidor, independientemente del reloj del dispositivo.

Un fallo revierte ficha, matrícula, tutela, confirmación y auditorías. Reintentar
el mismo envío devuelve el mismo resultado sin duplicarlos; variar su contenido
produce conflicto. Solicitudes concurrentes no crean dos matrículas abiertas.
Los comandos de retiro y reingreso comparten el espacio de solicitudes y
rechazan reutilizaciones cruzadas. Un recibo de retiro antiguo nunca finaliza
la matrícula nueva.

Flutter exige revisar las selecciones y marcar recepción de la confirmación.
Cambiar docente, categoría, grupo o fecha desmarca esa declaración. El calendario
parte de la fecha recibida del servidor. Ante resultado incierto, conserva el
mismo envío en memoria para reintentar; no anuncia éxito ante una denegación.
La consulta de la alumna vuelve a depender de las relaciones nuevas vigentes.

## Verificación y límites

Pasaron 103 pruebas enfocadas, incluidas 17 nuevas de reingreso: identidad
permanente, no restauración de tutelas/facultades, categorías, fechas, permisos,
rollback y concurrencia. Pierre ejecutó las 36 pruebas de widget e informó
«36 all tests passed». La prueba manual en Render sigue pendiente.

`club.0011_student_reentry` se ensayó en una rama temporal de Neon. Conservó
nueve fichas, matrículas, tutelas, categorías, auditorías y tres avisos. Se probó
inserción/lectura de confirmación con el rol SQL operativo y luego rollback.
La base de demostración no se modificó durante el ensayo.

Después del despliegue de `d4d3105`, Pierre registró el reingreso de Emilia y
confirmó «Matrícula: Habilitada». Verificación posterior de solo lectura encontró
la misma ficha y UUID, una matrícula nueva, la anterior finalizada, confirmación
externa de Natalia registrada por `admin_demo` y una tutela nueva con consulta
habilitada, sin pago ni justificación. La tutela antigua sigue revocada y se
conservan las nueve alumnas.

Pierre confirmó también que `camila.solis` vuelve a ver a Emilia junto con
Antonia y Martina. No se atribuye a estas respuestas una revisión manual del
historial ni una comprobación manual con docente. El reingreso queda verificado;
HU03 conserva otros pendientes y no se declara cerrada en su totalidad.
