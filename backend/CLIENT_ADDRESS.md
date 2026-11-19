# Identificación del cliente en la demostración de Render

Este incremento prepara una identidad de red compartida por el bloqueo de
login de Axes y el límite de solicitudes de activación. No añade todavía el
límite de login independiente por IP ni declara completada HU01.

## Frontera de confianza

`config.settings` ignora las cabeceras de IP. Solo `config.settings_render`
habilita `TRUST_RENDER_EDGE_CLIENT_IP`, para este servicio web público detrás
de Cloudflare y los balanceadores privados de Render.

`accounts.client_address.get_client_address` acepta `CF-Connecting-IP` cuando
la conexión directa proviene de una dirección RFC1918, IPv6 privada ULA o del
ingreso local `127.0.0.1`/`::1` observado en Render, y la
cabecera contiene una única IP pública unicast válida. Normaliza IPv6 y las
direcciones IPv4 mapeadas en IPv6. Rechaza listas, puertos, ámbitos de interfaz,
direcciones reservadas y valores excesivamente largos.

No se interpreta `X-Forwarded-For`, `X-Real-IP` ni `True-Client-IP`. El helper
no reescribe `REMOTE_ADDR`. Si falta metadata válida del borde o el peer no
coincide con la frontera configurada, se conserva la dirección de conexión.
En ese caso los límites pueden seguir agrupando clientes: este fallback no
equivale a una identificación real comprobada.

Esta configuración presupone el ingreso público de Render. Una dirección
privada por sí sola no autentica un proxy. No reutilizar este perfil en un VPS,
servidor directamente accesible ni con procesos no confiables capaces de llegar
al origen. La red privada del workspace y los componentes del proveedor forman
parte de esta frontera de confianza.

Fuentes revisadas:

- [Render: tráfico por Cloudflare y dirección del proxy](https://render.com/articles/how-render-handles-ddos-attacks).
- [Cloudflare: CF-Connecting-IP, subpeticiones Workers y X-Forwarded-For](https://developers.cloudflare.com/fundamentals/reference/http-headers/).

## Verificación

Catorce pruebas cubren resolución de dirección, entradas manipuladas,
fallback, ausencia de mutaciones de metadata y aislamiento entre solicitudes.
Las pruebas de integración usan las vistas reales: un bloqueo de una cuenta
desde un cliente no bloquea al segundo cliente del mismo proxy; cambiar XFF
no evade el bloqueo; el perfil directo ignora cabeceras; activación comparte
la misma identidad y sus contadores continúan seudonimizados con HMAC.

Se ejecutan las pruebas con base PostgreSQL temporal y datos sintéticos.
No hacen falta migraciones ni nuevas dependencias. Las pruebas locales no
demuestran que Render entregue las cabeceras en la forma esperada.

Antes de declarar verificado el comportamiento en nube, desplegar y comprobar
el login contra el dominio real con cabeceras fabricadas, consultando solamente
las filas de esos intentos sintéticos. No publicar IP, contraseña ni token en
la respuesta de la API o en los informes. No probar un bloqueo contra el
administrador real.

La primera comprobación del servicio desplegado detectó que el ingreso final
usa loopback. El resolver inicial no incluía ese caso y conservaba la dirección
del proxy. Se añadió expresamente para el perfil Render, manteniendo ignoradas
las cabeceras en el perfil local incluso cuando la conexión es por loopback.
