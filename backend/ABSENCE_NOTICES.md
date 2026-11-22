# HU08 — Avisos de ausencia informativos

## Decisión aprobada del MVP

Pierre aprobó expresamente avisar ausencias futuras y fechas ya pasadas,
con motivo opcional, sin certificados ni adjuntos y sin modificar asistencia.
Se conservan fechas informadas y fecha real del aviso. Esto sustituye el flujo
médico del prototipo; no se atribuye aprobación institucional definitiva al
club ni se modifican los informes 1 y 2.

El bloque incluye registro, consulta autorizada y contexto informativo junto
a asistencia/progreso. No hay aprobación médica, plazo de cinco días,
alarmas de custodia, recordatorios automáticos ni recepción de avisos telefónicos.
Esos canales externos no se registran como si el apoderado hubiese usado la app.

## Datos, fechas y reintentos

`AbsenceNotice` conserva UUID, alumna, autora, tutela utilizada, fechas desde/hasta,
motivo opcional, origen fijo `app`, recibo UUID/HMAC y fecha de creación del
servidor. `AbsenceNoticeEvent` conserva el registro de la operación y responsable,
sin duplicar el texto opcional. Ambos usan claves protegidas contra cascadas.
No hay endpoints de edición o eliminación de estos avisos en este bloque.

La clasificación anticipado/posterior/mismo día/período combinado usa las fechas
visibles y la fecha de registro en Santiago; no cambia al pasar los días.
Una fecha del mismo día no se presenta como prueba de haber avisado antes de
la hora de clase. La fecha del dispositivo no determina la fecha de auditoría.

Por razones técnicas, cada aviso admite hasta 366 días y fechas futuras hasta
un año desde el día actual del club, sin un plazo retrospectivo médico de
cinco días. Las fechas deben ser coherentes y no anteriores al nacimiento
cuando ese dato consta en la ficha. Avisar un día sin entrenamiento no crea
una clase ni una ausencia.

Un reintento idéntico reutiliza el UUID y no duplica aviso/auditoría. Cambiar
datos de un UUID usado devuelve conflicto. La misma autora no puede registrar
otra vez exactamente el mismo período para esa alumna. Períodos parcialmente
superpuestos o avisos de distintas personas se conservan como comunicaciones
separadas; no se suman como ausencias ni modifican el porcentaje.

Registro y auditoría comparten transacción. El orden de bloqueo comienza por
la alumna, coherente con sustitución de tutela/reingreso; el bloqueo de autora
usa NO KEY para permitir referencias FK. La tutela vigente y su facultad se
revalidan incluso al repetir un envío. Fallar la auditoría revierte el aviso.

## Roles y minimización

`GET/POST /api/ausencias/` consulta la bandeja paginada o registra un aviso.
Solo el apoderado activo con tutela vigente y `can_justify_absence` puede
registrar. La matrícula debe estar vigente y haber comenzado. Administración
y docentes consultan, sin crear avisos ni suplantar a un apoderado.

Las facultades son independientes:

- `can_view` permite consultar los avisos autorizados, sin conceder registro.
- `can_justify_absence` permite registrar y consultar los propios avisos,
  aunque no se tenga consulta deportiva. El selector entrega solo la identidad
  mínima necesaria de esas alumnas; no habilita fichas, progreso o asistencia.
- Quitar solo justificar bloquea nuevas escrituras; consultar puede continuar
  si su facultad separada sigue activa. Revocar tutela corta el acceso vigente.

La docente necesita asignación vigente. Ve avisos de sus grupos según los
períodos de pertenencia y solo las fechas del aviso que intersectan esos
períodos, sin revelar fechas de otros grupos. Los límites de días son de
Santiago y respetan el fin exclusivo de un período de grupo.

El texto opcional se entrega solo a su autora y administración. Docentes y
otros apoderados autorizados reciben fechas e información mínima sin ese texto.
El formulario pide no incluir diagnósticos ni datos de salud; no solicita
documentación. JSON estricto rechaza adjuntos, certificados, actor, hora,
origen telefónico y estado de asistencia enviados como campos adicionales.
No se permite carga multipart. No se expone RUN, nacimiento ni nombres de usuario.

## Relación con asistencia y progreso

La clase muestra avisos que cubren su fecha local de inicio y solo para las
alumnas del listado autorizado. Se muestran como máximo los tres más recientes
por alumna e indican el total, mediante una consulta con funciones de ventana.
El contexto entrega solo la fecha de esa clase, autora y hora del aviso,
sin motivos. No reemplaza la marca docente ni concede acceso a otras alumnas.

La aplicabilidad se deriva del estado actual:

- Ausente: aviso asociado informativamente; la marca sigue Ausente.
- Presente: aviso conservado como información, no aplicable como ausencia actual.
- Sin confirmar: el aviso no completa ni confirma la lista.
- Cancelada: no genera ausencias por existir un aviso.

Ausente→Presente→Ausente actualiza esa interpretación al consultar, sin borrar
el aviso o la historia docente. No se almacena una bandera de justificación
que quede desactualizada. Progreso añade un indicador por clase, sin cambiar
numerador, denominador, exclusiones o porcentaje.

Flutter añade «Avisos de ausencia» al inicio y al progreso individual. El
apoderado elige alumna autorizada y fechas en calendario; el motivo es opcional.
En tutela la etiqueta visible pasa a «Avisar ausencias», conservando el campo
de permisos existente. No se concede esa facultad a cuentas existentes por
migración ni por poder consultar. Administración la gestiona explícitamente.

Un envío incierto conserva cuerpo y UUID en memoria incluso al volver y reabrir.
Un conflicto exige consultar; no se presenta como éxito. Denegación/error retira
los datos anteriores y expiración propaga cierre de sesión. La paginación usa
el host configurado. No hay caché sensible persistente ni APK de distribución.

## Verificación y límites

Pasaron 63 pruebas enfocadas de backend en PostgreSQL temporal, sin saltos:
28 de avisos, 20 de asistencia y 15 de progreso. Incluyen fechas pasadas/futuras,
facultades independientes, revocación, IDOR, fechas docentes recortadas,
privacidad de motivo, unicidad, rollback, consultas paginadas y concurrencia.
Comprueban también que avisar no marca asistencia y que corregir conserva el
aviso y su auditoría. La base local de la aplicación quedó intacta.

`club.0018_absence_notices` pasó en la rama temporal
`br-square-unit-bd7kpf37`, con caducidad 23-11-2026 19:33:49 UTC. Conservó
nueve fichas, permisos, historia, notas, asistencias y avisos existentes. Las
tablas nuevas quedaron vacías y no se otorgó facultad de justificar. Se
comprobaron permisos de almacenamiento del rol operativo y restricciones con
rollback; eso no sustituye las pruebas de autorización de la API. Las huellas
de producción no cambiaron durante el ensayo. Posteriormente se verificó
la migración aplicada en producción y los privilegios del rol operativo.

La aplicación y la suite de 96 pruebas de widget compilan. Las diez nuevas
comprueban creación sin motivo, permisos, fechas del servidor, selección,
reintentos, duplicado, limpieza, paginación y contexto sin alterar asistencia
ni porcentaje. Pierre ejecutó la suite nativa y confirmó las 96 pruebas
aprobadas. Pierre confirmó el despliegue de `638fc7e` y las comprobaciones
manuales con Camila, Natalia y administración.

Camila registró cuatro avisos para Emilia: posterior (21/11/2026), del mismo
día (22/11/2026), combinado (01/11–30/11/2026) y anticipado (23/11/2026).
La facultad de avisar fue habilitada explícitamente por administración; no
se concedió automáticamente. La asistencia permaneció Presente y el resumen
conservó el 100 %. Natalia consultó sin botón de registro y vio los dos avisos
correspondientes a la clase del 21/11. Administración consultó los cuatro
avisos sin poder registrarlos como apoderada.

La sonda HTTPS automática del agente no completó la conexión por timeout;
no se presenta como prueba aprobada. La comprobación funcional remota fue
realizada por Pierre desde la aplicación. No se generó una APK nueva.
El bloque no declara cerradas todas las integraciones HU08/HU07.
