# Corrección de importes de cobros sin pagar — MVP

Solo Súper Admin puede corregir un importe. La alumna, el tipo de concepto y su
período permanecen iguales. La operación anula el original y emite un reemplazo
del mismo tipo, con otro UUID, motivo obligatorio, responsable y fecha del
servidor. La tarifa general no cambia. Cada versión queda vinculada a su
antecesora y al cobro original; solo la última conserva deuda pendiente.

El vencimiento nuevo es el mayor entre el anterior y cinco días calendario
desde la corrección. Una mensualidad puede corregirse a cero y queda sin cobro;
un extraordinario de cero se retira mediante la anulación existente.

## Controles

- Se exige `expected_amount` y un importe nuevo distinto, entero y válido.
  No se reciben alumno, período, fechas, responsable ni UUID del reemplazo.
- La anulación y la emisión nueva comparten una transacción. Un error en el
  registro o en la auditoría revierte ambas. El original conserva sus datos.
- Bloqueos de PostgreSQL serializan corrección, pagos y transferencias. Solo
  existe un sucesor de cada versión y un registro original por período/concepto.
- Los cobros pagados, ya anulados o con intentos Flow abiertos o inciertos se
  rechazan. Los intentos cerrados se verifican nuevamente con Flow fuera de la
  transacción financiera, revalidando sus resultados antes de escribir.
- Repetir la misma solicitud devuelve el mismo reemplazo. Un identificador
  reutilizado con otros datos se rechaza.
- Si aparece un pago tardío de una versión anterior, se conserva como excedente
  y se bloquean nuevas operaciones de cobro sobre los reemplazos hasta conciliar.
- Un reemplazo de una demostración real conserva el entorno real del original.
  El importe debe seguir autorizado por la configuración del servidor; no se
  convierte silenciosamente en un cobro Sandbox.
- El apoderado ve las relaciones entre cobros y el saldo actualizado. El motivo
  administrativo se reserva para Administración.

`POST /api/cobros/<monthly|extraordinary>/<UUID>/corregir/` recibe
`request_id`, `expected_amount`, `amount` y `reason`. La respuesta contiene el
recibo de corrección y ambos UUID. Flutter solo muestra éxito cuando ese recibo
coincide con el cobro y los valores enviados; tras un fallo de red conserva el
identificador para consultar el mismo envío.

## Migración y verificación

La migración `club.0027_charge_corrections` agrega las relaciones y el motivo,
y conserva las restricciones de unicidad de los registros originales mediante
índices parciales. Las correcciones solo se emiten por el endpoint autorizado.
El emisor ordinario y el trabajo mensual continúan rechazando duplicados.
Las columnas nuevas aceptan las inserciones del código anterior durante el
despliegue. Después de emitir reemplazos no se debe revertir esta migración a
la unicidad anterior: la recuperación debe conservar las versiones y su historial.

Se aprobaron 184 pruebas enfocadas de backend y 45 de interfaz. La migración se
probó en `br-proud-violet-bdcxppjv`, copia temporal de Neon con caducidad; los datos
preexistentes se conservaron y las inserciones sintéticas se revirtieron. La
migración de la base principal se realiza al desplegar en Render.

Este bloque no mueve dinero ni gestiona reembolsos. El registro y seguimiento de
devoluciones corresponde al siguiente bloque. Los informes 1 y 2 no se modifican.
