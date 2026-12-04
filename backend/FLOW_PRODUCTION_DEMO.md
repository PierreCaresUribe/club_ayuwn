# Flow real — demostración acotada, desactivada inicialmente

El perfil permite pagos reales de demostración de monto reducido, separados
de Sandbox y de los cobros generales del club. Registrar una deuda no efectúa
un pago: el apoderado autorizado lo completa personalmente en Flow.

Las nuevas demostraciones se crean en el formulario único de cobros
extraordinarios, con la casilla de ingreso parcial desmarcada, importe $351 y
cobro inmediato. Solo Administración puede emitirlas. Se confirma el aviso de
dinero real y el servidor exige configuración de producción habilitada. No se
configuran UUID ni se despliega por cada cobro. El tipo interno queda persistido
y no se transforma a Sandbox al pausar nuevos pagos.

## Separación de entornos

Las variables existentes `FLOW_API_KEY`, `FLOW_SECRET_KEY` y
`FLOW_ENVIRONMENT=sandbox` permanecen para Sandbox. Sus órdenes conservan ese
entorno y se siguen consultando con sus propias credenciales.

Las demostraciones nuevas usan el tipo explícito `demo`, sin lista ni límite
de diez cobros. Por compatibilidad, las demostraciones antiguas pueden seguir
seleccionadas mediante una lista de hasta **10 cobros extraordinarios** por UUID.
Cada demostración requiere un cobro independiente: un concepto pagado no vuelve
a cobrarse, y reconsultar el mismo intento no crea otro pago. El valor inicial es $351 CLP,
según el mínimo entero derivado de la ayuda de Flow: importe mayor a $350.
El medio disponible y la comisión dependen de la cuenta real; la demostración
solicita el medio de tarjetas `paymentMethod=1`. La frontera técnica de esta
versión es $351–$1.000 CLP; no es una regla comercial del club.

Variables nuevas de Render:

| Variable | Uso |
|---|---|
| `FLOW_PRODUCTION_API_KEY` | API Key de la cuenta real. Privada. |
| `FLOW_PRODUCTION_SECRET_KEY` | Secret Key real, independiente de Sandbox y de las claves Django/JWT. Privada. |
| `FLOW_PRODUCTION_ENABLED` | `false` inicialmente. Permite detener nuevas órdenes y ocultar el checkout local. |
| `FLOW_PRODUCTION_CHARGE_ID` | UUID del primer extraordinario autorizado; compatible con la configuración anterior. |
| `FLOW_PRODUCTION_CHARGE_IDS` | UUID de otros extraordinarios autorizados, separados por comas. Máximo 10 distintos contando el anterior. |
| `FLOW_PRODUCTION_DEMO_AMOUNT` | `351`; debe coincidir con el cobro, sin recalcularlo ni modificarlo. |
| `FLOW_PRODUCTION_MERCHANT_NAME` | Nombre público del titular/comercio receptor confirmado en Flow. |

Las claves se introducen en Render, nunca en el chat, Flutter, Git ni el portal.
Para preparar varias demostraciones, Administración registra previamente varios
extraordinarios de $351 con conceptos distintos (por ejemplo «Demostración real
1» y «Demostración real 2»), y agrega sus UUID a la lista. Cada pago completado
mueve otros $351 reales y está sujeto a las condiciones y comisiones de Flow.
Tener el mismo importe no incorpora un cobro automáticamente a producción.
Una lista inválida o con más de 10 UUID distintos bloquea la creación; no se
recorta silenciosamente. Conservar los UUID anteriores evita cambiar su
clasificación. Pausar se hace con `FLOW_PRODUCTION_ENABLED=false`.
El nombre mostrado se declara administrativamente; no sustituye la comprobación
de titularidad y habilitación en Flow. Una consulta técnica de API no acredita
por sí sola que la cuenta bancaria esté habilitada para recibir liquidaciones.

## Controles

- El enlace de checkout se entrega solo al apoderado que creó la orden, con
  facultad vigente, importe pendiente y plazo no vencido. La huella del comercio
  se compara con la clave del entorno de esa orden (producción o Sandbox).
- El servidor elige el entorno; el cliente no puede elegir URL, monto, moneda o
  entorno de la orden. El cobro elegido para producción no vuelve a Sandbox al
  pausar su habilitación.
- Flutter distingue dinero real, muestra importe/receptor y pide confirmación.
  Solo entonces envía `confirm_real_payment=true`. Un cliente anterior que no
  confirme expresamente recibe una denegación antes de crear la orden real.
- Solo el apoderado actualmente autorizado puede iniciar la operación.
- Las solicitudes reales se firman y se dirigen exclusivamente a
  `https://www.flow.cl/api`; el checkout debe pertenecer a `https://www.flow.cl`.
  Sandbox sigue limitado a su propio host. HTTPS verifica certificados y no
  sigue redirecciones del proveedor.
- La orden conserva entorno y nombre del receptor. Los identificadores y tokens
  del proveedor son únicos **dentro de cada entorno**: un número Sandbox igual
  a uno real no mezcla ni bloquea sus registros.
- Confirmaciones y reconsultas eligen credenciales según el entorno almacenado,
  incluso después de pausar nuevas órdenes. Se conservan la capacidad privada
  del callback, firma de solicitudes, comparación de importe/referencia/moneda,
  exclusión de comercios asociados, bloqueos e idempotencia existentes.
- Solo el pago verificado acredita un concepto. La vuelta del navegador y el
  mensaje del dispositivo no acreditan. Timeouts y discordancias mantienen
  revisión. Un excedente conserva evidencia y no se acredita dos veces.
- Historial y cobros distinguen `Pagado · Flow real` de `Pagado en pruebas` y de
  transferencias manuales de prueba. El historial consulta únicamente el entorno
  de la orden, sin cargar tokens, enlaces de checkout o correo del pagador.
- Pausar la función no cancela una orden ya creada en Flow ni devuelve dinero.
  No se incorpora un mecanismo de devoluciones automáticas.

## Orden de habilitación

1. Confirmar cuenta real, registro completo, titular/receptor autorizado y medio
   de tarjetas habilitado en Flow. Sandbox y producción son cuentas distintas.
2. Desplegar el código con producción desactivada. La migración `club.0026` debe
   probarse en rama aislada antes del despliegue.
3. Desde Administración registrar un extraordinario general inmediato de $351
   para la alumna, sin marcar ingreso parcial. No reutilizar un cobro pagado.
4. Configurar las variables privadas/públicas anteriores, manteniendo `false`.
5. Comprobar la API real con la sesión de Súper Admin:
   `POST /api/pagos/flow/produccion/comprobar/`, cuerpo `{}`. Esta comprobación
   únicamente consulta `payment/getTransactions`; descarta los datos y no crea
   órdenes ni pagos. El endpoint rechaza a docentes/apoderados y parámetros extra.
6. Verificar la versión actualizada de Flutter y realizar manualmente cada pago
   en la página oficial de Flow. El tipo `demo` queda habilitado automáticamente;
   no requiere configurar su UUID ni otro despliegue por cada nueva demostración.
   El titular introduce sus datos y completa personalmente la autorización.
7. Comprobar confirmación del servidor, historial, saldo y registro en Flow.
   Repetir la consulta debe conservar una sola acreditación.
8. Desactivar nuevas órdenes al terminar la demostración. Conservar las claves
   de cada entorno para verificar operaciones pendientes; no sobrescribir las
   claves de Sandbox con las de producción.

## Duración de la sesión

Las sesiones nuevas de la API duran 30 minutos absolutos desde el login. La
actividad no renueva ese plazo y los tokens anteriores conservan su vencimiento
original. El JWT permanece solo en memoria. Logout, desactivación y recuperación
siguen invalidando el acceso mediante la sesión de Django. No se incorpora un
refresh token ni almacenamiento persistente de credenciales.

Vencer o cerrar la sesión no cancela una orden abierta en Flow. La confirmación
se verifica entre servidores usando las credenciales del entorno guardado en la
orden, independientemente del login del apoderado. Tras volver a iniciar sesión,
se consulta el mismo cobro/intento antes de considerar cualquier pago nuevo.

## Evidencia preparada

La corrección del enlace de producción pasó 71 pruebas de backend y 33 pruebas
nativas de interfaz. Incluyen un enlace real no nulo para su apoderado creador,
ocultación a otros usuarios/órdenes pagadas o vencidas y apertura web directa sin
otra petición previa. No se crearon nuevas órdenes remotas durante esa revisión.

La ampliación a varios cobros y sesiones de 30 minutos pasó 98 pruebas enfocadas
de autenticación, recuperación y pagos en PostgreSQL temporal. Incluyen dos
demostraciones con recibos independientes, bloqueo de repetición de un cobro
pagado, límites de la lista y callback sin sesión después de pausar la creación.
Todas las llamadas a Flow en esas pruebas fueron simuladas. No hay cambios de
esquema ni es necesaria una nueva migración para esta ampliación.

164 pruebas de backend aprobadas en PostgreSQL temporal separado de la aplicación,
incluyendo transporte real simulado, alcance de un cobro, roles, confirmación
expresa, integridad, reintentos, concurrencia y compatibilidad financiera.
La base local original se conservó y el PostgreSQL temporal se detuvo/eliminó.
Las llamadas del proveedor en estas pruebas son simuladas: no demuestran un pago
real ni la habilitación de una cuenta de producción.

45 pruebas nativas de Flutter verifican avisos de dinero real, confirmación o
cancelación, validación estricta de host/entorno/receptor y los flujos Sandbox,
historial y revisión existentes. No sustituyen la prueba manual final con Flow.

La migración `0026` se aplicó únicamente a la rama temporal de Neon
`br-nameless-resonance-bdb75miz`, con caducidad `2026-11-27T00:05:03Z`.
Se conservaron todas las filas de negocio existentes; se probaron los índices
por entorno, los límites de importe y el receptor obligatorio con el usuario
operativo y se revirtieron las inserciones sintéticas. Las huellas de la rama
principal no cambiaron y su migración sigue pendiente. No hubo llamadas a Flow
durante esta prueba. La credencial temporal de migración se eliminó de la caché
local tras terminar; solo se conservan metadatos públicos y el informe.

Referencias: [ayuda de Flow](https://web.flow.cl/es-cl/ayuda/) y
[API oficial](https://developers.flow.cl/en/api).


## Alta automática desde la app (actualización 4 de diciembre de 2026)

El formulario registra el tipo interno de demostración al confirmar un
extraordinario general inmediato de $351 con la configuración real habilitada. El tipo persistido `purpose=demo` selecciona producción
automáticamente: no requiere agregar su UUID a Render ni desplegar por cobro.
El servidor exige exactamente $351, cobro inmediato, configuración real válida
y `FLOW_PRODUCTION_ENABLED=true`. La opción se oculta si no está disponible.
Registrar el concepto no crea una orden Flow ni realiza un pago. El apoderado
necesita tutela vigente y facultad de pago, y confirma expresamente dinero real.
El tipo no cambia a Sandbox si se pausa producción. Los conceptos anteriores
con `entry` u `other`, incluso de $351, mantienen su clasificación; la lista de
UUID sigue siendo compatible para las demostraciones antiguas, sin limitar el
número de nuevas demostraciones explícitas. No se habilitan pagos reales
generales ni acceso de otras alumnas. Idempotencia, bloqueo y conciliación
continúan vigentes. Los cobros demo tienen monto fijo: se pueden anular mediante
el flujo autorizado cuando no hay pago ni operaciones pendientes, no cambiar
arbitrariamente su importe. No se utiliza este tipo en la entrega Docker aislada
con pagos externos deshabilitados. Desplegar API y portal una sola vez para
incorporar esta función; la APK requiere actualización para mostrar el nuevo tipo.


## Formulario unificado (4 de diciembre de 2026)

La interfaz no ofrece categorías adicionales. Administración registra un cobro
general, escribe $351 y elige cobro inmediato, sin marcar ingreso parcial.
Si la API informa que la verificación real está habilitada, el resumen avisa
expresamente que el cobro utilizará dinero real y, tras confirmar, envía el tipo
interno `demo`. El servidor vuelve a validar importe, configuración y permisos,
y conserva ese tipo para determinar el entorno sin depender de una lista de UUID.
Otros importes, ingreso parcial, cobro diferido o configuración no habilitada no
se convierten automáticamente a producción. Una petición real ya preparada que
llegue tras pausar producción se rechaza; no se degrada silenciosamente a Sandbox.
La denominación técnica `demo` persiste para aislamiento y auditoría; no supone
que cualquier importe del prototipo tenga pagos reales habilitados.


## Formulario único con casilla de ingreso parcial

Se elimina el selector «Tipo de concepto». El formulario inicia como cobro
general y conserva concepto, período, monto, cobro y motivo. La casilla opcional
«Corresponde a ingreso a mitad de mes» selecciona internamente `entry`, muestra
la orientación y conserva los controles de duplicidad del servidor. Desmarcarla
retira la orientación sin cambiar el importe escrito. Las solicitudes pendientes
conservan su clasificación e identificador para reintentos. Un extraordinario
general de $351 e inmediato sigue utilizando la habilitación real ya definida,
con aviso y confirmación; marcar ingreso parcial no lo convierte en pago real.
