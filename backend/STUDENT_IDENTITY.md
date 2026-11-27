# HU03 — Datos de ficha e identidad de alumnas

Decisión vigente del MVP, actualizada por Pierre el 27 de noviembre de 2026:
nombre y apellidos y nacimiento son obligatorios en la ficha de la alumna;
domicilio y RUN son opcionales. Grupo, categoría inicial confirmada y apoderado
principal autorizado siguen siendo necesarios para completar el alta.
La ficha conserva su UUID permanente, independiente del RUN y las matrículas.
El contacto pertenece al apoderado: no se pide celular propio a la alumna.
Esta decisión sustituye la obligación de teléfono en la ficha elegida el día 20;
no constituye aprobación institucional del club ni modifica los informes 1/2.

Los criterios nuevos llamados CA03.8–CA03.12 en la conversación amplían el
prototipo. Su numeración coincide parcialmente con criterios anteriores:
este documento no sustituye el CA03.8 de retiro ni modifica los informes 1/2.

## Validación y acceso

- Alta: nombre con al menos dos componentes y fecha válida no futura.
  En alta, edición y reingreso, Flutter permite elegir el nacimiento solamente
  desde el calendario, sin escritura ni cambio al modo de entrada de texto.
  Django mantiene la validación de fecha aunque se llame a la API directamente.
- Contacto: Administración gestiona celular, domicilio y RUN de cuentas adultas
  en «Cuentas y acceso → Datos de contacto e identidad». Apoderados y docentes
  requieren celular en el alta; domicilio y RUN son opcionales. Las cuentas
  antiguas pueden completarse después. El prefijo chileno `+56 9` es automático.
- Domicilio de la alumna: elección explícita entre `none` (sin domicilio),
  `guardian` (domicilio del principal vigente) y `custom` (domicilio diferente).
  El valor por defecto es sin domicilio: no se supone convivencia. El modo
  compartido consulta la cuenta principal vigente, sin copiar su RUN ni duplicar
  su dirección en la ficha. Si cambia el principal o su dirección, cambia el
  domicilio consultado; el formulario lo explica. No se usa un segundo tutor.
  Si el principal carece de domicilio, guardar ese modo se rechaza y se ofrecen
  las otras opciones. El modo diferente exige escribir una dirección.
- La migración `club.0032` conserva domicilios existentes como `custom`, sin
  atribuirlos automáticamente al principal. La referencia no restablece tutelas
  revocadas; el reingreso comprueba el apoderado elegido para la nueva matrícula.
- Compatibilidad: no se borran ni se trasladan automáticamente números antiguos
  de las alumnas. La API acepta ese campo de clientes anteriores pero lo ignora;
  no lo expone en perfiles ni lo exige para completar la ficha. No se atribuye un
  número a una apoderada sin revisión humana.
- RUN: omitir, vacío o `null` significa sin registrar. Si se proporciona,
  valida formato y DV módulo 11, acepta puntos, guion o forma compacta y guarda
  `cuerpo-DV` con K mayúscula. La base exige formato canónico y unicidad entre
  valores no nulos. El DV se comprueba en Django; no se consulta un registro civil
  ni se demuestra identidad o titularidad mediante ese cálculo.
- El detalle administrativo y el formulario de reingreso muestran estos datos
  solo a Administración activa. Listas, docentes y apoderadas no reciben RUN,
  domicilio, nacimiento ni teléfono nuevos. Las respuestas usan `no-store`.
- Las modificaciones comprueban revisión vigente y permisos en el servidor.
  Matrícula finalizada sigue sin admitir edición ordinaria: los datos faltantes
  se completan al reingresar, conservando la ficha y creando un período nuevo.
- Historial registra responsable, instante del servidor y campos modificados.
  No copia automáticamente los valores de RUN, teléfono, domicilio o nacimiento.
  Los recibos guardan un HMAC del contenido validado para detectar reintentos
  diferentes, sin otra copia completa de esos datos. No es cifrado de la ficha.

## Posibles duplicados

Un RUN existente detiene la operación con HTTP 409 y permite abrir su ficha;
no admite excepción por motivo escrito. Sin RUN, una coincidencia de las palabras
del nombre, ignorando orden, mayúsculas, tildes y separadores, pide revisión humana.
Se muestran hasta diez candidatas con nombre, nacimiento si existe e identificador.
La comparación es una alerta de posibles coincidencias, no una identificación
infalible: no detecta todos los errores tipográficos y puede encontrar homónimas.

Administración puede abrir la ficha existente y usar su reingreso si está retirada.
No se fusionan ni reactivan registros automáticamente. Para crear una persona
distinta con nombre coincidente debe registrar un motivo de diferenciación;
la operación deja ese motivo en auditoría. Este mecanismo es una decisión técnica
del prototipo, no una política de identificación aprobada por el club.
Las escrituras de identidad se serializan mediante un bloqueo transaccional de
PostgreSQL y la unicidad SQL protege el RUN también ante solicitudes simultáneas.

## Conservación y estado de verificación

`club.0012_student_identity` agrega los campos y prepara claves de comparación
a partir de los nombres ya existentes. Las nueve fichas de demostración no
reciben nacimientos, teléfonos, domicilios ni RUN inventados por la migración.
Quedan con perfil pendiente (`profile_complete=false`); al guardar su ficha o
completar un nuevo reingreso se exige nacimiento y teléfono. La migración no
retira matrículas ni modifica tutelas, UUID, categorías o confirmaciones previas.

Pasaron 121 pruebas de backend enfocadas (18 nuevas de identidad), incluidas
concurrencia, autorización, privacidad, rollback, unicidad, reintentos y reingreso.
Se ensayó la migración en una rama temporal de Neon: conservó las nueve fichas,
matrículas, tutelas, auditorías, confirmación de reingreso y tres avisos. Las
escrituras de prueba del rol operativo se revirtieron y producción quedó igual.

La aplicación y la suite de 40 pruebas de widget compilan. Pierre ejecutó la
suite nativa e informó «40 all tests passed». La comprobación manual de esta
nueva funcionalidad está pendiente. No se generó APK de distribución ni se
desplegó este cambio durante su preparación.

Tras desplegar `a3acaf5`, se verificó la migración y conservación de las nueve
fichas en Neon mediante SQL de solo lectura. Pierre confirmó que Emilia guarda
nacimiento y teléfono, permite omitir domicilio/RUN y conserva los datos al
reabrir. El ajuste posterior del prefijo móvil compila junto con la suite;
esta compilación no se contabiliza como otra ejecución nativa de las 40 pruebas.

Referencias del cálculo del DV: [SII, formato de envío electrónico](https://www.sii.cl/ccp/formato_envio_cp_electronico.pdf)
y [Mineduc, PAES M2 de invierno 2026](https://acceso.mineduc.cl/wp-content/uploads/2025/06/PAES-INVIERNO-M2.pdf).
