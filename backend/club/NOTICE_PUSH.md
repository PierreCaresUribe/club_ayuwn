# Notificaciones automáticas de avisos — MVP

Publicar un aviso y cancelar un entrenamiento crean entregas persistentes dentro
de la misma transacción. No se contacta Firebase mientras existen bloqueos de la
operación. Un rollback también descarta las entregas. Repetir la publicación no
crea otro aviso ni otro envío.

Solo se seleccionan instalaciones verificadas y vigentes que pueden consultar
ese aviso; se excluye al autor. Cancelaciones usan la selección histórica del
aviso urgente existente. Antes de cada envío se comprueban nuevamente la cuenta,
vinculación, consentimiento, tutela/asignación y que el aviso no esté retirado.
La autorización de consulta sigue aplicándose al abrir la aplicación.

FCM recibe únicamente el título del club y «Tienes un aviso para consultar».
No se incluyen alumnas, grupo, motivo, título del aviso, importes ni enlaces.
La señal urgente utiliza prioridad alta; esto no garantiza entrega inmediata.
Un tag estable de Android reduce tarjetas duplicadas después de un timeout,
pero no constituye garantía de entrega exactamente una vez.

## Operación

1. Aplicar la migración por el flujo Django habitual y desplegar.
2. En Render establecer `NOTICE_PUSH_ENABLED=true`. Se conservan el proyecto y
   archivo de credenciales Firebase ya configurados. Sin la variable no se envía.
3. GitHub Actions reutiliza el secreto de tareas `MONTHLY_JOB_SECRET`, con firma
   ligada al propósito y ruta exclusivos de notificaciones. No necesita claves
   de Firebase. Ejecutar primero «Notificaciones de avisos» / simulation.
4. Habilitar la variable de repositorio `NOTICE_PUSH_SCHEDULE_ENABLED=true` para
   el respaldo programado cada cinco minutos. GitHub puede demorar la ejecución;
   no es un SLA de cinco minutos. También admite ejecución manual apply.

Tras el commit se intenta despertar un trabajador acotado en segundo plano,
sin retrasar la respuesta de publicación esperando HTTP. La cola PostgreSQL
permanece aunque Render reinicie. Cada ejecución procesa hasta dos entregas.
El programador retoma pendientes y leases vencidos. Hay tres intentos como
máximo, espera de uno y cinco minutos entre fallos y caducidad de 24 horas.
No se incorporan avisos históricos ni nuevos dispositivos a publicaciones ya
existentes. Una instalación no registrada se revoca sin afectar otras nuevas.

`accepted` significa aceptado por FCM; no demuestra recepción o lectura.
Los contadores no contienen FIDs, usuarios ni contenido. Los fallos definitivos
quedan registrados; la bandeja de avisos permanece disponible.

## Comprobación manual pendiente del despliegue

- Android autenticado como apoderado, notificaciones activadas y app en segundo
  plano: un aviso autorizado de administración genera una señal genérica.
- Cancelar un entrenamiento autorizado genera la señal del aviso urgente.
- Otro grupo, tutela/asignación revocada, dispositivo desactivado, aviso retirado
  antes del envío o cierre de sesión impiden nuevos envíos elegibles.
- Publicar desde web funciona aunque el receptor sea Android. iOS y web push
  siguen fuera de este bloque. En primer plano Android no garantiza una tarjeta
  del sistema; el aviso se consulta desde la bandeja.
