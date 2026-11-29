# Portal web — prueba local

Esta etapa permite usar el proyecto Flutter existente en el navegador del PC.
Comparte usuarios, permisos y datos con la aplicación Android: las solicitudes
siguen llegando a Django en Render y PostgreSQL en Neon. El menú lateral aparece
en pantallas grandes. La autorización sigue dependiendo del servidor.

El portal todavía no está publicado. El servidor de vista previa escucha solo
en `127.0.0.1`, sirve exclusivamente `build/web` y dirige `/api/` al servicio
HTTPS fijo de Render. No contiene claves de la base de datos o Firebase, no
guarda tokens, no reenvía cookies ni cabeceras de identidad del proxy, rechaza
otros orígenes y no sigue redirecciones. Desactiva la caché de respuestas.
No se cambió CORS ni la configuración remota de Render o Neon.

## Compilar

Desde PowerShell normal o integrado en VS Code:

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
& "C:\dev\flutter\bin\flutter.bat" build web --debug --no-pub --no-wasm-dry-run --pwa-strategy=none --no-web-resources-cdn --csp "--dart-define=API_BASE_URL=http://127.0.0.1:8765"
```

Es una compilación local de prueba. `--pwa-strategy=none` evita instalar una
caché offline y está disponible, aunque deprecado, en el SDK 3.47.8 utilizado.
El destino HTTP de loopback se admite únicamente en desarrollo; una compilación
productiva continúa exigiendo HTTPS. El puerto debe coincidir con el servidor.

El SDK creó `web/` mediante `flutter create . --platforms=web --no-pub`.
Se conservaron los archivos de Android y su entrada de migración en `.metadata`.
No se actualizaron dependencias ni se creó una APK.

## Abrir

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
..\.venv\Scripts\python.exe -B .\tools\preview_web.py
```

Mantener esa terminal abierta y visitar **http://127.0.0.1:8765/**, con esa dirección
exacta. El servidor utiliza `certifi`, ya incluido en el entorno Python existente.
Ctrl+C detiene la vista previa. No hace falta iniciar Django ni PostgreSQL locales.
Si Render está dormido, la primera solicitud puede tardar; el formulario permite
volver a intentar sin conservar la contraseña después de un acceso exitoso.

Primera comprobación manual: iniciar sesión como `admin_demo`, abrir Alumnas y
comprobar los registros de demostración. Después revisar Gestión y cerrar sesión;
Atrás o recargar no debe recuperar la sesión anterior. El acceso autenticado en
el navegador sigue pendiente de confirmación del usuario.

Las notificaciones de dispositivo siguen siendo una función Android. En web se
muestra una explicación y continúa disponible la bandeja de Avisos; no se solicita
permiso de notificaciones ni se configura Firebase Web. La prueba técnica de
notificaciones tampoco aparece en el navegador.

## Verificado el 25 de noviembre de 2026

- Compilación real del punto de entrada web y sus plugins a JavaScript mediante
  `dart2js` del SDK instalado; generación de ocho entradas de recursos con el
  generador oficial Flutter y dos shaders compilados para web con `impellerc`.
- El comando habitual de Flutter no pudo lanzar su compilador hijo debido a
  `CreateFile failed 5` en el entorno del agente. Se invocaron directamente los
  componentes oficiales; no se afirma que el comando completo haya terminado.
  El proyecto conserva el procedimiento estándar para ejecutarlo desde PowerShell.
- Carga visual del formulario real en Brave del PC.
- Vista previa y API remota: `/healthz/` devuelve 200 y `/api/alumnas/` sin sesión
  devuelve 401. Se comprobó la conexión después del arranque de Render.
- Seis pruebas del servidor local: caché, origen/host, rutas fuera de `build/web`,
  cabeceras reenviadas, redirecciones y tamaño/método de solicitudes.
- Veintiocho pruebas nativas de notificaciones Android aprobadas.

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
..\.venv\Scripts\python.exe -B -m unittest discover -s tools -p test_preview_web.py -v
```

No se declara comprobado todavía cada módulo financiero en navegador ni se
habilitan pagos reales. La publicación HTTPS será un bloque posterior, tras la
verificación manual del portal. Los informes académicos no se modificaron.

## Checkout Flow en web

El soporte posterior de demostración real está descrito en
`backend/FLOW_PRODUCTION_DEMO.md`. Una orden pendiente y autorizada ofrece
**Abrir Flow**. Crear la orden no intenta abrir automáticamente una pestaña:
el usuario pulsa ese botón con el enlace ya preparado, sin esperar otra consulta
HTTP antes del lanzamiento. Así se conserva el gesto directo que exige el
navegador. Al volver se comprueba el resultado en el servidor. Una consulta
incierta deshabilita la apertura hasta obtener una confirmación válida.
Android conserva la apertura automática y la reconsulta antes de reabrir.

Referencia: [limitaciones web de url_launcher](https://pub.dev/documentation/url_launcher_web/latest/).

Referencia del procedimiento estándar: [Flutter Web](https://docs.flutter.dev/platform-integration/web/building)
y [compilación y publicación](https://docs.flutter.dev/deployment/web).

## Publicación HTTPS en Render — preparación del 28 de noviembre

El archivo `mobile/render-static.yaml` prepara un sitio estático separado llamado
`club-ayuwn-web`. No crea otra API ni otra base de datos. Conserva el backend
`https://club-ayuwn.onrender.com` y los permisos por rol existentes. Este archivo
es independiente de `backend/render.yaml`: no sustituir la configuración del
servicio Django. **Preparado y probado localmente; publicación remota pendiente.**

El Blueprint se configura desde New → Blueprint, con el mismo repositorio/rama
`main` y la ruta personalizada `mobile/render-static.yaml`. Antes de crearlo,
revisar que proponga solamente un servicio estático y ningún servicio de pago.
La alternativa manual equivalente es New → Static Site: raíz `mobile`, comando
`bash tools/build_render_web.sh`, publicación `build/web`; copiar también las
reglas de cabeceras y reescritura del YAML. No usar Web Service para este frontend.

La compilación descarga Flutter 3.47.8 y verifica la revisión exacta
`737ba8f885dc774b53b442759999a312c9461e4e`, respeta `pubspec.lock` y compila
en release con la dirección pública de la API. CanvasKit se sirve desde el
propio sitio y no se habilita caché offline. El CSP permite las fuentes de
respaldo oficiales de Flutter en `fonts.gstatic.com`, además del propio sitio
y la API. No se copian `.env`, credenciales de Neon, claves de Flow ni cuentas
de servicio Firebase al sitio estático. No agregar secrets del backend al portal.

Una vez conocida la URL definitiva asignada por Render, configurar **en el
servicio Django existente** `CLUB_WEB_ORIGIN=https://DIRECCION-EXACTA.onrender.com`
y desplegar su código actualizado. Sin barra final. Esta variable no es secreta.
Sin ella, CORS permanece deshabilitado. Se admite un solo origen HTTPS exacto,
sin comodines, cookies de sesión entre sitios ni inclusión del portal en los
orígenes CSRF del Django Admin. Los tokens Bearer y la autorización por recurso
siguen siendo obligatorios. CORS no sustituye esos controles ni bloquea clientes
que no son navegadores.

Las cabeceras del sitio impiden enmarcarlo, desactivan la caché HTTP y restringen
los recursos externos. El sitio no tiene servidor persistente ni región propia;
usa la CDN de Render y sus límites de almacenamiento/tráfico/compilación vigentes.
La API gratuita conserva su posible demora al despertar. Las actualizaciones del
portal son manuales (`autoDeployTrigger: off`) para comprobarlas antes de mostrar.

Prueba después de publicar: abrir HTTPS, iniciar sesión como administración,
consultar Alumnas y Gestión, cerrar sesión y comprobar que recargar/Atrás no
recupera la sesión. Con una cuenta de apoderado, verificar su menú limitado.
Las notificaciones push continúan siendo Android; los avisos se consultan en web.
Publicar no crea ni confirma pagos; cualquier prueba de pago requiere la acción
expresa del usuario desde su cuenta autorizada.

Fuentes: [Render Static Sites](https://render.com/docs/static-sites),
[Blueprints](https://render.com/docs/blueprint-spec),
[configuración CORS](https://github.com/adamchainz/django-cors-headers).

## Cuentas de alumna — ampliación del MVP

Al registrar una alumna, Administración crea su ficha, matrícula, tutela y cuenta
de acceso en una sola operación y recibe el usuario y código de activación.
Puede comenzar desde Alumnas → Registrar alumna o desde Gestión → Cuentas y
acceso → Alumnas → Crear alumna: ambos caminos usan el mismo formulario.
Debe verificar la identidad antes de registrar y entregar el código. No se pide
teléfono a la alumna ni se copian RUN, domicilio o contactos a su cuenta.
Para fichas anteriores que todavía no tienen usuario se conserva Alumnas →
Opciones de la ficha → Cuenta de alumna, sin repetir la inscripción.
Una cuenta se vincula a una sola ficha y una ficha a una sola cuenta. El vínculo
queda auditado y protegido contra UPDATE/DELETE/TRUNCATE del rol operativo.
Desactivar el acceso no borra ni reasigna la identidad.

Ficha y cuenta se guardan en una sola transacción: un fallo de cuenta, activación
o auditoría revierte el alta completa. Reintentar el mismo envío conserva la
ficha y el usuario y no revela ni renueva el código. Los reintentos de altas
antiguas no crean cuentas automáticamente. El cambio que unifica estos flujos
no añade migraciones: actualizar primero Django y luego el portal estático.

El código sigue el flujo existente: contraseña elegida por su titular, código
de un uso, vencimiento y límite de intentos. Los nuevos códigos, recuperación
y activación/desactivación se gestionan en Gestión → Cuentas y acceso → Alumnas.
No se puede convertir una cuenta adulta en cuenta de alumna cambiando su rol.

La alumna tiene una pantalla propia con cuatro secciones:

- Mi ficha: nombre, grupo y categoría actuales.
- Horarios: clases elegibles según su historial de matrícula/grupo, desde hoy
  hasta 90 días después; 20 registros por página, incluidas las canceladas.
- Notas: sus evaluaciones y la nota vigente, sin operaciones docentes.
- Avisos: publicaciones generales y de su grupo actual, excluidas las retiradas.

La consulta usa `/api/alumna/mi-informacion/`, sin identificador de alumna
enviado por el cliente. El servidor obtiene la ficha del vínculo autenticado.
Una lista explícita en la autenticación JWT bloquea para este rol las demás
rutas autenticadas y las escrituras de negocio. Las operaciones de seguridad
(activación, recuperación y cierre de sesión) mantienen sus controles propios.
No se habilitan pagos, avisos de ausencia, contactos familiares, listas de
alumnas ni edición de datos. Las notificaciones push y marcas de lectura no se
amplían al nuevo rol en este bloque; puede leer los avisos dentro de su pantalla.

Retirar a la alumna impide iniciar sesión y consultar su información con un
token anterior. Desactivar su cuenta también revoca sus sesiones. El cliente
limpia la pantalla ante 401/403 y revalida al volver del segundo plano. No guarda
el token ni los datos deportivos de forma persistente. El acceso requiere una
matrícula no finalizada; el estado suspendida conserva la consulta, coherente
con los demás perfiles de lectura.

Despliegue: publicar primero Django con las migraciones `accounts.0013` y
`club.0034`; su arranque reconstruye y verifica los permisos del rol operativo.
Después publicar el sitio estático desde el mismo commit. No se crean cuentas
ni se cambian registros de alumnas automáticamente durante la migración.
La APK anterior necesita una compilación posterior para mostrar estas pantallas;
no se genera una nueva sin la petición del usuario.

Comprobación manual pendiente de esta ampliación: crear una cuenta desde una
ficha habilitada, activarla, entrar y consultar las cuatro secciones; verificar
que no aparecen operaciones de escritura; cerrar sesión; desactivar el acceso
desde Administración y comprobar la denegación. La decisión de incorporar este
perfil pertenece al diseño del MVP y no modifica los informes académicos 1/2.
