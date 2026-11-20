# Categoría deportiva inicial — HU03

Catálogo confirmado por Pierre el 20-11-2026 a partir de la respuesta del club:

| Código | Nombre |
|---|---|
| INICIO | Inicio |
| INTERMEDIO | Intermedio |
| PREPARACION | Preparación |
| FEDERADA | Federada |

La categoría es independiente de `current_group`. No cambia horarios,
asignaciones docentes ni tutelas. «Federada» es una categoría interna y no
acredita inscripción oficial en una federación.

## Registro y consulta

El alta nueva por `POST /api/alumnas/registro/` requiere `category` con uno de
los códigos del catálogo. El GET de opciones devuelve `categories`. Categoría,
ficha, tutela principal, registro idempotente y evento histórico se guardan en
la misma transacción; un fallo revierte todo. Repetir el identificador con
datos distintos produce conflicto. Los reintentos exactos de altas anteriores
sin categoría siguen funcionando y no alteran una categoría añadida después.

Las fichas existentes conservan `NULL`, mostrado como «Sin categoría
registrada». La migración no deduce nivel por grupo ni rellena datos deportivos
supuestos. Administración puede registrar una sola vez su categoría inicial
mediante `POST /api/alumnas/<id>/categoria-inicial/` con `category` y `revision`.
Se bloquean la cuenta y la ficha, se revalida el rol activo y se comprueba la
revisión. Una ficha modificada o ya clasificada devuelve HTTP 409: recargar
antes de continuar, sin sobrescribir ni duplicar el evento histórico.

Lista paginada y detalle muestran categoría y nombre. La consulta mantiene los
filtros actuales de asignación docente y tutela: compartir categoría nunca
permite consultar otra alumna. Docentes y apoderadas no pueden registrar la
categoría inicial por este endpoint. La edición administrativa de nombre/grupo
rechaza `category`, junto con cualquier otro campo desconocido.

El historial administrativo conserva antes/después, cuenta responsable y fecha
del servidor. Flutter obtiene las opciones del backend y no calcula ascensos.
Los cambios posteriores de nivel, evaluaciones y sus autorizaciones pertenecen
a HU05; este incremento no los implementa ni cierra toda HU03.

## Compatibilidad y demostración

`club.0008_student_category` añade un campo nullable y una restricción de los
cuatro códigos. El código anterior puede seguir leyendo e insertando filas
durante el despliegue. Tras actualizar el backend, una app antigua que intente
crear una ficha sin categoría recibirá HTTP 400; debe usar el formulario nuevo.

El operador de datos ficticios conserva los payloads originales al reintentar
altas existentes. Para una carga nueva necesita un mapa explícito
`initial_categories` por clave de alumna; si falta algún valor, se detiene antes
de crear cuentas o fichas. No asigna categorías por el nombre del grupo. Las
categorías de los fixtures de pruebas no se aplican a las nueve alumnas de Neon.

## Verificación antes del despliegue

Pasaron 221 pruebas de backend en PostgreSQL temporal, incluidas 18 nuevas de
categorías, validación de permisos y códigos, auditoría, rollback, reintentos
antiguos y solicitudes simultáneas. La base local de la app permaneció igual.
Pierre ejecutó las 23 pruebas de widget desde PowerShell y compartió el resultado
`00:09 +23: All tests passed!`. Tras desplegar `b057059`, Pierre registró
Intermedio para Emilia Rojas desde el emulador y confirmó el evento en historial.
También observó que el registro inicial no permite volver a cambiar categoría;
los cambios posteriores de HU05 siguen pendientes. Esta respuesta no confirma
por sí sola el grupo conservado ni una nueva alta con categoría. No generar una
APK de distribución sin petición de Pierre.

La migración se ensayó en una rama temporal de Neon: conservó las nueve fichas
y los tres avisos (incluidos los retirados), y dejó las categorías existentes
sin registrar. Se comprobó escritura con el rol operativo y rechazo SQL de un
código inválido, deshaciendo las escrituras del ensayo. Las huellas de las
tablas de la base de demostración permanecieron iguales. Este ensayo no aplicó
la migración a la rama de demostración.
