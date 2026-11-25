# Navegación adaptable del prototipo

La cuenta autenticada utiliza una barra inferior en celulares y un menú lateral
a partir de 900 píxeles lógicos de ancho. Inicio ofrece accesos mediante tarjetas.

- Administración: Inicio, Alumnas, Actividad, Avisos y Gestión. Gestión reúne
  Finanzas (mensualidades, pagos y tarifas), Personas (cuentas y asignaciones)
  y preferencias.
- Docentes: Inicio, Alumnas, Actividad, Avisos y Más.
- Apoderados: Inicio, Mis alumnas, Avisos, Mis cobros y Más. Entrenamientos y
  avisos de ausencia también están disponibles desde Más.
- Una cuenta sin un rol reconocido conserva únicamente Inicio y preferencias.

Las opciones visibles no otorgan permisos: Django continúa autorizando cada
solicitud. Las pantallas existentes conservan sus operaciones y su botón Atrás.
Cambiar de sección descarta la pila y los formularios abiertos de la sección
anterior; volver a un módulo consulta sus datos otra vez. Cambiar el ancho de la
ventana conserva la ruta actual. No se precargan todas las secciones ni se
almacenan sus datos o credenciales en el dispositivo.

Cerrar sesión elimina inmediatamente toda la navegación privada, incluso sin
red. Una respuesta de sesión vencida elimina también los diálogos superiores y
limpia las credenciales. La instancia de navegación se identifica mediante una
generación local, nunca mediante el JWT. El registro de notificaciones mantiene
su activación y limpieza ya existentes.

## Verificación automatizada — 25 de noviembre de 2026

46 casos aprobados con el motor nativo `flutter_tester` del SDK instalado:

- 10 casos nuevos: navegación, Atrás, descarte de borradores, redimensionado,
  opciones por rol, texto ampliado y caducidad real HTTP 401 con diálogo abierto.
- 8 casos de salida local, errores de red, timeout y respuestas tardías.
- 28 casos de registro de notificaciones, consentimiento y cambio de sesión.

Se ejecutaron las declaraciones y aserciones originales mediante un lanzador
local porque el CLI de Flutter tiene restricciones de subprocesos en este entorno.
No se presenta este resultado como una ejecución de `flutter analyze` ni como una
verificación de todas las funciones de negocio. No hubo cambios en el backend.

## Comprobación manual pendiente

En la terminal de `flutter run`, pulsar **R** para reiniciar la app. Comprobar:

1. Administración: navegar por Alumnas, Actividad, Avisos y Gestión; abrir un
   módulo y un detalle, volver con Atrás y comprobar que la barra permanece.
2. Apoderado: acceso visible a Mis cobros y ausencia de gestión administrativa.
3. Cerrar sesión y comprobar que Atrás no recupera la cuenta anterior.

La adaptación a pantallas grandes se utiliza ahora también en la prueba local
de Flutter Web descrita en [WEB_DEMO.md](WEB_DEMO.md). El formulario carga en el
navegador y la conexión con la API se comprobó; la revisión autenticada por el
usuario y la publicación HTTPS siguen pendientes. No se generó una APK de
distribución ni se cambió Render, Neon o los informes académicos.
