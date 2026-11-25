# Versiones verificadas y recuperación del código

El repositorio GitHub `PierreCaresUribe/club_ayuwn` conserva el historial de
commits publicados. Render usa ese mismo repositorio como origen; subir para
Render también guarda el código en GitHub. Un commit local aún no publicado
no está respaldado en GitHub.

## Puntos de recuperación

Después de verificar un bloque de dos o tres funcionalidades relacionadas:

1. Guardar un commit descriptivo con el cambio y su evidencia de pruebas.
2. Publicarlo en GitHub y desplegarlo en Render cuando corresponda.
3. Completar la comprobación manual.
4. Crear una etiqueta anotada, descriptiva y única para ese estado comprobado.
5. Publicar la etiqueta explícitamente en GitHub. `git push origin main` por sí
   solo no publica todas las etiquetas locales.

No mover una etiqueta ya publicada a otro commit: crear otra versión con un
nombre diferente. Los commits intermedios siguen disponibles aunque no tengan
etiqueta propia. No hace falta crear otra copia del repositorio por versión.

## Punto anterior: mvp-fichas-grupos-verificado-v1

Identifica el código desplegado y comprobado en `25b95a0`, junto con la
documentación posterior de su comprobación. Incluye fichas, matrículas,
tutelas, reingreso, datos de contacto, RUN opcional, traslados con motivo y
períodos de grupo sin superposición. No significa que toda HU03 o todo el MVP
estén terminados.

Evidencia: 132 pruebas enfocadas de backend, 46 pruebas de widget ejecutadas
por Pierre, ensayo de `club.0013_student_group_periods` en rama temporal de
Neon y comprobación manual del traslado de Emilia con período anterior
cerrado y nuevo vigente. El código de autenticación, cuentas y avisos existente
forma parte de la instantánea; no se afirma que todos los controles futuros de
esas historias estén implementados o que se hayan vuelto a probar manualmente.

Para publicar este punto desde la raíz del repositorio:

```powershell
git push origin main
git push origin mvp-fichas-grupos-verificado-v1
```

## Punto anterior: mvp-entrenamientos-verificado-v1

Conserva el código desplegado en `b3c57f2` y la documentación de su prueba manual.
Incluye creación y consulta autorizadas de entrenamientos, cancelación con
motivo y aviso urgente persistente para apoderados destinatarios. Conserva
también las funciones del punto anterior.

Evidencia: 63 pruebas enfocadas de backend, 54 pruebas de widget informadas por
Pierre, ensayo de migración `club.0014_training_sessions`, verificación SQL y
salud HTTPS tras despliegue, y cuatro pasos manuales con Súper Admin y apoderada.
No implica que asistencia o push estén implementados.

Publicar este punto:

```powershell
git push origin main
git push origin mvp-entrenamientos-verificado-v1
```

## Punto anterior: mvp-asistencia-verificado-v1

Conserva el código desplegado en `cfabaad` y la documentación de su verificación.
Incluye registro íntegro de asistencia, correcciones con motivo por cualquier
docente vigente del grupo según CA04.12 e historial autorizado, manteniendo
los bloques anteriores. No declara terminadas HU04 o HU08.

Evidencia: 47 pruebas enfocadas de backend, 63 pruebas de widget informadas por
Pierre, ensayo de `club.0015_attendance`, comprobaciones SQL/HTTPS y pruebas
manuales con docente original, reemplazante, apoderada y Súper Admin. El
reemplazo temporal se revocó conservando las asignaciones habituales y datos.

```powershell
git push origin main
git push origin mvp-asistencia-verificado-v1
```

## Punto anterior: mvp-evaluaciones-verificado-v1

Conserva el código desplegado en `f14dab1` y la documentación de su verificación.
Incluye registro de evaluaciones numéricas, corrección de nota propia con
motivo e historial autorizado. Administración y apoderados solo consultan;
la corrección de notas ajenas y el cambio docente de categoría no forman
parte de este bloque. No declara terminadas HU05 o HU07.

Evidencia: 36 pruebas enfocadas de backend, 71 pruebas de widget informadas por
Pierre, ensayo de `club.0016_evaluations` en rama temporal y comprobación de
migración, privilegios y HTTPS en producción. Pierre verificó registro,
corrección e historial con Natalia y consulta sin edición con Camila y
administración. Conserva los bloques anteriores.

```powershell
git push origin main
git push origin mvp-evaluaciones-verificado-v1
```

## Punto anterior: mvp-categorias-docentes-verificado-v1

Conserva el código desplegado en `4a40fb7` y la documentación de su verificación.
Incluye decisión docente explícita de categoría, motivo e historial autorizado,
sin cambiar grupo, matrícula o evaluaciones. Administración y apoderados
consultan sin edición deportiva ordinaria. Conserva los bloques anteriores.

Evidencia: 50 pruebas enfocadas de backend, 78 pruebas de widget informadas
por Pierre, ensayo de `club.0017_category_change_commands` en rama temporal,
verificación de migración/privilegios/HTTPS/ruta nueva en producción y pruebas
manuales con Natalia, Camila y administración. La discrepancia entre Live y
la versión servida dejó de observarse después de desplegar sin caché; no se
estableció su causa exacta. No declara cerrado todo el MVP ni HU07.

```powershell
git push origin main
git push origin mvp-categorias-docentes-verificado-v1
```

## Punto anterior: mvp-progreso-asistencia-verificado-v1

Conserva el código desplegado en `c282c12` y la documentación de su verificación.
Incluye asistencia por alumna/período, porcentaje con denominador y exclusiones,
historial paginado y acceso integrado a evaluaciones/categorías. No requiere
migraciones nuevas y conserva los bloques anteriores.

Evidencia: 45 pruebas enfocadas de backend, 86 pruebas de widget informadas
por Pierre, verificación HTTPS y consultas API por los tres roles, denegación
de alumna ajena y contraste de contadores con SQL de solo lectura. Pierre
verificó con Camila resumen de Emilia, exclusión de clase cancelada, filtro
mensual y enlaces. No declara terminada HU07 ni su integración futura con HU08.

```powershell
git push origin main
git push origin mvp-progreso-asistencia-verificado-v1
```

## Punto anterior: mvp-avisos-ausencia-verificado-v1

Conserva el código desplegado en `638fc7e` y la documentación de su verificación.
Incluye avisos pasados y futuros con motivo opcional, consulta autorizada e
información contextual en asistencia y progreso, sin cambiar las marcas ni
el porcentaje. Conserva los bloques anteriores.

Evidencia: 63 pruebas enfocadas de backend, 96 pruebas de widget informadas
por Pierre, ensayo de `club.0018_absence_notices` en rama temporal y verificación
SQL de migración y privilegios en producción. Pierre confirmó cuatro tipos
de aviso con Camila, consulta docente y administrativa sin registro, dos avisos
en la clase del 21/11 y conservación de Presente y 100 %. La sonda HTTPS
automática terminó en timeout; la prueba funcional remota fue manual.
No declara terminadas todas las integraciones HU08/HU07.

```powershell
git push origin main
git push origin mvp-avisos-ausencia-verificado-v1
```

## Punto anterior: mvp-tarifas-verificado-v1

Conserva el backend desplegado en `012cf8c`, la interfaz ajustada en `79638cd`
y la documentación de su verificación. Incluye tarifas por grupo y mes,
excepciones por alumna con beca de cero pesos, retirada de excepción,
prioridad individual/grupal e historial administrativo. Conserva los bloques
anteriores. No emite mensualidades ni procesa pagos y no declara cerrada HU09.

Evidencia: 50 pruebas enfocadas de backend, 104 pruebas de widget iniciales
informadas por Pierre y diez pruebas de tarifas actualizadas tras el ajuste
de interfaz. La suite ampliada de 106 compila, sin afirmar una nueva ejecución
completa. Se ensayó `club.0019_monthly_tariffs` en rama temporal y se verificaron
migración y privilegios en producción mediante SQL de solo lectura. Pierre
confirmó el flujo administrativo y la selección de vigencia en el formulario.
Las denegaciones de otros roles se comprobaron de forma automatizada.

```powershell
git push origin main
git push origin mvp-tarifas-verificado-v1
```

## Punto actual: mvp-cobros-extraordinarios-verificado-v1

Conserva el código desplegado en `8bfd5ee` y la documentación de las pruebas.
Incluye cobros extraordinarios con importe manual, sugerencia opcional editable,
referencia grupal sin exigir excepciones para cada alumna, cobro inmediato o
programado y conceptos separados. La regla de prorrateo obligatorio quedó
sustituida; las cuotas anteriores se conservan con su cálculo histórico.
El apoderado dispone de Mis cobros con ordinarias y extraordinarios, totales
autorizados y programados separados. Conserva los bloques anteriores.

Evidencia: 69 pruebas enfocadas de generación/tarifas/extraordinarios y 53 del
incremento consolidado, sin sumarlas como pruebas únicas. Pierre confirmó dos
ejecuciones enfocadas distintas de 19 widgets y las pruebas manuales de Martina,
Amanda y consulta de Camila. La suite completa de 127 compila; no se afirma una
nueva ejecución nativa completa. `0021` se ensayó en rama temporal de Neon y
se verificó aplicada en producción con SQL de solo lectura, sin transformar la
cuota emitida bajo la regla anterior.

El comando ordinario está preparado y probado; el programador periódico no
está activado. Flow, pagos conjuntos y correcciones financieras siguen
pendientes. Esta etiqueta no declara terminada HU09 ni contiene los datos.

```powershell
git push origin main
git push origin mvp-cobros-extraordinarios-verificado-v1
```

## Anulación de cobros verificada

Etiqueta anotada: `mvp-anulacion-cobros-verificada-v1`.
Incluye anulación de mensualidades y extraordinarios por Súper Admin, motivo,
auditoría, bloqueo de pagos/Flow incierto y exclusión de totales del apoderado.
Backend, migración aislada y 28 pruebas nativas Flutter verificados. Pierre
confirmó el flujo desplegado como Administración y como apoderado.
No incluye devoluciones ni resolución automática de excedentes (RC03),
no declara completada HU09 y no contiene los datos de Neon.

## Recuperación de acceso verificada

Etiqueta anotada: `mvp-recuperacion-acceso-verificada-v1`.
Incluye recuperación por identidad verificada por administración, código de treinta
minutos/cinco intentos, consumo único, contraseña definida por la persona, auditoría
y revocación de sesiones. Migración aislada, backend y 18 pruebas nativas aprobados.
Pierre verificó la recuperación de Natalia Ferrada desplegada en Render; la consulta
posterior confirmó el consumo, la auditoría y las sesiones anteriores revocadas.
No declara completada toda HU01 ni contiene datos de Neon o la contraseña nueva.

## Firebase Android verificado

Etiqueta anotada: `mvp-firebase-android-verificado-v1`.
Incluye configuración pública del proyecto Firebase, SDKs oficiales, prueba de
registro FID y recepción genérica. Pierre confirmó 14 pruebas nativas, compilación
Android y recepción real de un mensaje de Firebase Console en el emulador.
El envío automático de avisos desde Django y la autorización de destinatarios
siguen pendientes. No declara completada HU06 ni incluye identificadores de
dispositivos concretos o credenciales privadas de envío del servidor.

## Registro de notificaciones verificado

Etiqueta anotada: `mvp-registro-notificaciones-verificado-v1`.
Incluye credencial de servidor separada, prueba de posesión FCM de uso único,
vinculación por cuenta, cierre/cambio de sesión y selección de permiso posterior
al login con respeto a rechazos y desactivación local. Se verificaron 71 pruebas
de backend, migración aislada en Neon, 42 pruebas con motor Flutter y registro
real manual y automático en Android con permiso concedido. La comprobación remota
de solo lectura encontró los desafíos consumidos y un único dispositivo elegible
del administrador de demostración.

No incluye todavía envío automático de avisos/cancelaciones, audiencias y reintentos;
no declara completada HU06. No contiene claves privadas, identificadores reales
de instalaciones, contraseñas, datos de Neon ni APK de distribución. El primer
diálogo en una instalación nueva y el opt-out tras reiniciar siguen sin una nueva
comprobación manual física, aunque están cubiertos por pruebas de lógica.

```powershell
git push origin main --follow-tags
```

## Recuperación segura

Consultar el historial o abrir una rama desde la etiqueta permite revisar y
recuperar el código sin borrar versiones posteriores. No ejecutar por rutina
`reset --hard`, forzar `main` ni eliminar migraciones o datos para volver atrás.
Antes de desplegar código antiguo se comprueba su compatibilidad con el esquema
de la base; una etiqueta de Git no revierte PostgreSQL automáticamente.

Las etiquetas no contienen las filas de Neon, contraseñas, archivos `.env`,
credenciales ni copias cifradas privadas. La recuperación completa requiere
también un respaldo de datos compatible y los secretos del entorno guardados
por separado. Las ramas temporales de ensayo con caducidad no sustituyen una
copia independiente de la base de datos.
