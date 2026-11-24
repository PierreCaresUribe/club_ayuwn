# HU09 — Cobros extraordinarios de monto manual

Incremento de pagos posterior: `FLOW_PAYMENTS.md` añade acreditación verificada
en Flow Sandbox para conceptos exigibles, conservando cada cobro por separado.

## Decisión que sustituye el prorrateo

El 23/11/2026 Pierre aprobó reemplazar el proporcional automático de un ingreso
a mitad de mes por un monto fijado por Súper Admin según lo autorizado por la
directiva. Se exige concepto, período, motivo y monto CLP entero positivo. No
se impone un proporcional. También admite otros conceptos
autorizados. Es una decisión del MVP, sin atribuir validación institucional
definitiva y sin modificar informes académicos.

Las ordinarias de meses completos conservan la selección automática de tarifa
individual → grupal y sus vencimientos. Un ingreso posterior al primer día del
mes exige extraordinario en ese primer período; no se cobra automáticamente
ni un proporcional ni el mes completo. Desde el siguiente mes puede emitirse
su ordinaria según la tarifa configurada.

## Referencia opcional aprobada posteriormente

Pierre pidió conservar el proporcional como **sugerencia editable**, sin volver
a imponerlo al cobro. El formulario ofrece «Ver monto orientativo» y, si hay
datos suficientes, «Usar monto sugerido». Consultar nunca cambia el importe
escrito. Usar la referencia lo copia al campo y permite editarlo nuevamente;
el POST conserva el importe manual confirmado, aunque sea distinto.

Django calcula la orientación por días calendario inclusivos desde el ingreso
hasta fin de mes, según tarifa individual/grupal conocida de ese período,
redondeando una vez al peso con `ROUND_HALF_UP`. La tarifa normal se configura
una vez por grupo/mes; las excepciones individuales son solo para casos
particulares. No se exige una excepción por cada alumna para obtener referencia.

Si consta el grupo al ingresar, usa ese grupo. Cuando ese historial es
incompleto, puede orientar usando la tarifa del **grupo actual**, identificada
expresamente como referencia actual, sin reconstruir ni cambiar períodos
deportivos. Esta alternativa solo pertenece a la sugerencia opcional; no
cambia las reglas temporales de emisión ordinaria ni crea deuda. Si falta la
tarifa grupal, el mensaje nombra el grupo y pide configurar su monto una vez,
sin recomendar crear excepciones para todas las alumnas.

No usa el reloj del móvil. Si no hay grupo o tarifa de referencia, existe ya
un cobro de ingreso/ordinaria o hay una matrícula ambigua, no ofrece un
importe. Esto no bloquea un monto manual autorizado cuando el registro
sea válido; las prohibiciones de duplicar conceptos/ingresos siguen aplicándose.
Una referencia cero no genera un cobro ni obliga a elegir otro importe.

`GET /api/alumnas/<id>/cobros-extraordinarios/sugerencia/?period=YYYY-MM` es
solo administrativo y no crea deuda ni eventos de emisión. La respuesta
indica `is_binding=false`. La sugerencia no es un campo obligatorio ni un
importe validado como mínimo/máximo por el registro. Se descartan respuestas
tardías al cambiar período/tipo o comenzar un envío; nunca sobrescriben el
monto manual. El monto definitivo mantiene motivo, actor y auditoría.

## Registro, fechas y conceptos separados

`ExtraordinaryCharge` conserva UUID, alumna, concepto, tipo (ingreso parcial u
otro), período de referencia, monto autorizado, motivo, modalidad de cobro,
mes de cobro, vencimiento, responsable, hora del servidor y recibo. El período
de referencia no se reemplaza por el mes en que se cobrará.

- **Inmediato:** fecha de vencimiento igual al día real del registro en
  Santiago. No se aplica aquí la prórroga de cinco días de una ordinaria
  emitida tarde: Administración está eligiendo exigibilidad inmediata.
- **Mes siguiente:** mes siguiente al registro, mostrado en el formulario;
  vencimiento configurable del 1 al 31, inicialmente 5, ajustado al último
  día si ese mes es más corto. Antes de iniciar ese mes se muestra Programado.
  El servidor valida el mes esperado para evitar que un formulario abierto
  durante un cambio de mes cambie silenciosamente de calendario.

Los conceptos se almacenan individualmente y se consultan por su mes de cobro.
No se suman dentro de una ordinaria ni se sobrescribe su importe. Un pago
conjunto deberá vincular cada concepto cuando se integre el módulo de pagos;
este incremento todavía no crea órdenes de pago ni acredita dinero.

No hay edición/borrado de cobros emitidos por la API. Las correcciones
financieras autorizadas y auditadas quedan para un flujo específico posterior.
La migración tampoco corrige automáticamente datos anteriores.

## Permisos e integridad

Solo Súper Admin activo registra. Se conserva actor real y motivo en un evento
de emisión atómico con el cobro; fallo de auditoría revierte ambos. Consulta
por Administración o apoderado con tutela vigente y `can_pay`, independiente
de consulta deportiva. Docentes no acceden. El motivo administrativo no se
expone a apoderados; el nombre mostrado del emisor es Administración.

Se comparte el bloqueo financiero transaccional con tarifas y ordinarias.
UUID por emisor y HMAC de contenido permiten repetir un envío incierto sin
duplicarlo. Alterar el contenido del mismo UUID produce conflicto. El importe
es un entero positivo hasta 2.147.483.647 CLP, límite técnico del almacenamiento.
JSON estricto rechaza actor, fecha y estado enviados por el cliente.

Un concepto normalizado por alumna y período no se registra otra vez con un
UUID nuevo. Los conceptos distintos deben tener descripciones distinguibles.
Solo hay un cobro de ingreso parcial por alumna/período; si ya existe una
ordinaria en ese período, se bloquea ese segundo cobro de ingreso. Se requiere
revisión/corrección auditada en lugar de duplicar una cuota con otra descripción.
Otros conceptos autorizados permanecen separados. Unicidad y rangos están
respaldados por restricciones SQL; eso no afirma inmutabilidad frente al dueño
de la base de datos.

`GET/POST /api/cobros-extraordinarios/` lista/registra con paginación de veinte,
búsqueda por alumna y filtro por mes de cobro. Cada consulta vuelve a aplicar
la tutela y su facultad; respuestas y errores usan `no-store`.

Flutter añade acceso desde Mensualidades y pide confirmación del concepto,
período, monto y modalidad. Un envío incierto conserva su cuerpo y UUID en RAM
al cerrar y reabrir; los campos quedan bloqueados hasta resolverlo. Conflicto
exige actualizar; denegación retira datos visibles y expiración propaga salida.
No hay caché sensible persistente, nueva APK ni rediseño visual general.

La consulta del apoderado se unifica posteriormente en **Mis cobros** con las
ordinarias (`GUARDIAN_STATEMENT.md`). La pantalla separada permanece para
gestión administrativa; no es un paso que el apoderado deba descubrir para
ver sus extraordinarios.

## Conservación y automatización ordinaria

La base de demostración contenía una ordinaria proporcional de la regla
anterior. Se conserva exactamente con su instantánea y evento, identificada
como cálculo anterior. No se modifica su importe para aplicar retroactivamente
esta decisión ni se crea otro ingreso parcial sobre ella. Las vistas previas
nuevas usan versión 2 sin prorrateo.

`emit_monthly_charges` permite automatizar la generación de ordinarias
faltantes con un responsable Súper Admin activo y UUID determinista por
alumna/período. Por defecto solo simula. `--apply` emite las elegibles, conserva
las existentes y deja los casos incompletos en revisión. Cada cuota es atómica;
un fallo no revierte silenciosamente las otras cuotas ya emitidas. No crea
extraordinarios ni decide sus importes. No se ejecutó contra producción.

Ejemplo de simulación administrativa:

```powershell
python backend/manage.py emit_monthly_charges --actor admin_demo --month 2026-12 --due-day 5
```

La tarea periódica del alojamiento **aún no está activada**. El comando y su
idempotencia están preparados y probados; activar un programador requiere el
siguiente paso de despliegue. No debe confundirse esto con un cron ya funcionando.

## Verificación y pendientes

Pasaron 69 pruebas enfocadas: 22 de extraordinarios, 25 de ordinarias y 22 de
tarifas, con nueve casos de concurrencia en total. Incluyen importe manual sin
prorrateo, inmediato/mes siguiente, calendarios, independencia de conceptos,
permisos, duplicados, reversión de transacción ante fallo de auditoría,
conservación de una cuota histórica, bloqueo del ingreso duplicado y simulación/
repetición de la generación ordinaria, sugerencia opcional, monto manual
distinto, permisos y calendario/redondeo de referencia, prioridad del grupo
histórico y referencia actual identificada sin alterar historial. La base local
de uso quedó intacta.

`club.0021_extraordinary_charges` pasó en la rama temporal de Neon
`br-small-night-bd7re3tf`, con caducidad 24/11/2026 20:49:22 UTC. Se verificaron
almacenamiento con el rol operativo y restricciones con rollback de registros
sintéticos. Se preservaron exactamente las cuotas emitidas y el resto de los
datos de demostración. Las huellas de producción no cambiaron; no se aplicó
allí esta migración durante el ensayo. Posteriormente se verificaron en
producción `0021`, los privilegios operativos y la conservación de la cuota
anterior mediante SQL de solo lectura. La rama temporal no sustituye un respaldo.

La suite de 125 pruebas de widget compila, con diez pruebas nuevas de
extraordinarios y una de conservación visual de cuota anterior. Las dos
adicionales verifican que la respuesta tardía no sobrescribe el monto, que
usar la sugerencia permite volver a editarlo y que se puede continuar sin
referencia disponible. Pierre confirmó las 19 pruebas nativas enfocadas de
extraordinarios/mensualidades. Luego se ajustó la referencia grupal y se
repitieron las pruebas de backend correspondientes; la suite Flutter compiló.

Prueba manual: tarifa grupal de Grupo Tarde y referencia de Martina por
11.000, registrada como cobro inmediato. Con Amanda confirmó modificar el
importe sugerido a 12.000, conservar período noviembre y cobrar en diciembre
con vencimiento 05/12/2026. La consulta autorizada de Camila sin registro fue
confirmada; su unificación posterior se documenta en `GUARDIAN_STATEMENT.md`.
No se crearon automáticamente excepciones o facultades para estas pruebas.
Flow, el pago conjunto, correcciones financieras y el programador periódico
no se declaran completados por este bloque.
