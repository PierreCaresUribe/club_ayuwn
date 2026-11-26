# HU09 — Pago de prueba desde Flutter

La preparación posterior para un pago real acotado, todavía desactivado, se
documenta en [FLOW_PRODUCTION_DEMO.md](FLOW_PRODUCTION_DEMO.md). Exige una versión
actualizada de Flutter y confirmación expresa de dinero real; no cambia los
pagos Sandbox ya verificados en este documento.

Interfaz preparada sobre las órdenes de `FLOW_PAYMENTS.md`. Pierre confirmó las
20 pruebas nativas nuevas de Flow tras corregir la simulación del ciclo de vida;
las 19 de mensualidades/cierre de sesión pasaron en la ejecución anterior.
El 24/11/2026 Pierre completó el checkout de Sandbox desde el emulador para un
cobro extraordinario de $11.000 CLP. Se verificó en Neon un único abono y el
evento `verified_paid`. Pierre confirmó el estado «Pagado en pruebas» y que el
concepto dejó de sumar al pendiente tras actualizar Mis cobros. No se genera
APK de distribución y no se habilita dinero real.

## Recorrido

En “Mis cobros”, solo una fila exigible con `payable=true` y `can_pay_online=true`
ofrece **Pagar en Flow · prueba**. El servidor habilita esa capacidad únicamente
con `FLOW_ENABLED=true` y ambiente Sandbox; mantiene la consulta bajo tutela
vigente y facultad `can_pay`. Cuotas acreditadas, becas y cobros futuros no ofrecen
el botón. La pantalla administrativa no ofrece pagos en nombre del apoderado.

La nueva pantalla muestra alumna, concepto, monto y aviso de prueba sin dinero
real. Solicita el correo del pagador; envía solo correo e identificador aleatorio
del intento. Django decide monto, moneda, referencia y demás parámetros.
Un intento pendiente conserva sus datos aunque se ingrese otro correo después.

Se abre el navegador externo con `url_launcher` 6.3.3. Flutter valida destino
HTTPS exactamente `sandbox.flow.cl`, sin usuario, puerto, fragmento ni parámetros
adicionales al único token esperado. No entrega JWT ni claves de comercio al
navegador. No se solicitan ni almacenan tarjetas en Flutter o Django.

Al volver a Club Ayüwn se reconsulta a Django. Abrir el navegador o regresar
no prueba pago. Una nueva apertura de un enlace ya conocido exige reconsulta
confirmada. También existe **Comprobar estado**. No se aplica polling continuo.
Si Flow no confirma la consulta se conserva el estado anterior y se permite
reconsultar, sin crear otro pago.

## Estado y seguridad

- UUID y cuerpo del envío se conservan en RAM antes del POST. Un timeout o
  respuesta perdida permite **Reintentar el mismo envío**. No hay almacenamiento
  persistente de JWT, correo, enlace o borrador de pago.
- Volver atrás conserva el borrador en RAM de la bandeja; salir/cerrar sesión
  o descartar la bandeja lo elimina. El backend conserva la orden durable.
- Un nuevo intento solo se ofrece tras un rechazo o anulación registrados por
  el servidor. Excedentes y estados inciertos piden conciliación/reconsulta.
- HTTP 401 elimina el borrador y propaga expiración hasta el inicio de sesión.
  HTTP 403/404 elimina datos de la pantalla, enlace, correo y borrador.
- Respuestas de otra orden, importe, moneda, ambiente o concepto no abren el
  navegador. Se controla la ruta vigente y el ciclo de vida: salir de la pantalla
  o poner la app en segundo plano impide aperturas tardías.
- El reingreso desde el navegador verifica una vez. No vuelve a abrir Flow
  automáticamente. Un pago confirmado aparece como **Pagado en pruebas** y al
  volver a la bandeja se recargan los totales del servidor.

## Verificación preparada

Veinte pruebas Flutter nuevas cubren URI, envío mínimo, correo inválido, UUID
estable, timeout, regreso desde navegador, consultas inciertas, fallo de apertura,
respuestas discordantes, pérdida de permisos/sesión, salida y segundo plano,
nuevo intento tras rechazo, excedente e integración con la bandeja.
Compilación Dart/Flutter comprobada; no equivale a ejecución de widgets nativos.
La terminal administrada bloqueó los subprocesos de Flutter/análisis; `dart pub`
resolvió la dependencia y el compilador directo verificó el código.
La validación nativa fue completada por el usuario: 20 de Flow y 19 de regresión,
en ejecuciones separadas. La prueba inicial de retorno falló y se ajustó la
reconsulta al primer frame al retomar; la simulación del test usa el canal de
ciclo de vida para respetar los estados intermedios de Android. La prueba de
bandeja espera el desplazamiento y comprueba que el botón recibe el toque.

Dos pruebas nuevas de backend comprueban visibilidad por flag/ambiente, exclusión
de futuro/$0 y revocación de facultad. Se ejecutaron con la regresión de pagos
en PostgreSQL temporal (45 pruebas, sin omisiones; base local intacta).

El backend previo `f9eb319` quedó desplegado, con `0022_flow_orders` aplicada,
nueve alumnas y cero órdenes/acreditaciones al inicio de este bloque.
Se comprobó de nuevo la conexión real con Flow Sandbox, sin crear órdenes,
y se revocó la sesión temporal de administración.

## Comprobación manual tras pruebas nativas

1. Publicar/desplegar el backend de visibilidad, conservando las claves Sandbox.
2. Cambiar Render a `FLOW_ENABLED=true` mediante Save and deploy. No cambiar
   `FLOW_ENVIRONMENT=sandbox`.
3. Ejecutar `flutter pub get` y reiniciar por completo `flutter run` para cargar
   el nuevo plugin nativo. No basta hot reload para este cambio.
4. Entrar como apoderado autorizado, seleccionar un concepto pendiente y usar
   un correo controlado y solo credenciales/tarjetas oficiales de Sandbox.
5. Regresar a la app desde el navegador; comprobar estado, concepto “Pagado en
   pruebas” y nuevo total. Revisar el mismo concepto como administración.

Esta secuencia aún no se declara realizada. No se considera cerrada HU09.
Referencias: [url_launcher](https://pub.dev/packages/url_launcher),
[navegador externo](https://pub.dev/documentation/url_launcher/latest/url_launcher/LaunchMode.html).
