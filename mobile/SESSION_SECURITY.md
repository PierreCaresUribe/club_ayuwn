# Cierre de sesión en el prototipo

Al pulsar «Cerrar sesión», la pantalla de acceso se muestra de inmediato,
se descarta el token del estado de la app y se vacían usuario y contraseña.
No se permite otro inicio de sesión mientras termina el intento de revocación,
con un máximo de diez segundos de espera.

La app solicita a Django revocar la sesión mediante HTTPS y sin seguir
redirecciones. HTTP 204 confirma la revocación; HTTP 401 indica que el acceso
ya no es válido. Una pérdida de conexión, timeout u otra respuesta conserva
la salida local y muestra que el servidor no pudo confirmar el cierre.

Salir del dispositivo sin conexión no demuestra revocación en Django. El
token solo se conserva transitoriamente para esa petición; no se escribe una
cola de reintentos ni credenciales en almacenamiento persistente. Si la
petición no llega, el token emitido antes de salir podría seguir siendo válido
en el servidor hasta su vencimiento actual de cinco minutos o una revocación
administrativa. Este límite debe revisarse al incorporar refresh.

## Comprobación automática

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
& "C:\dev\flutter\bin\flutter.bat" test --no-pub --reporter expanded "--dart-define=API_BASE_URL=https://club-ayuwn.onrender.com"
```

Los ocho casos de `test/widget_test.dart` usan respuestas HTTP simuladas, sin
conectar a Neon o Render y sin credenciales reales. Comprueban el formulario,
la salida antes de recibir respuesta, HTTP 204/401/503/302, pérdida de red,
timeout, respuesta tardía y finalización después de desmontar la pantalla.
No sustituyen las pruebas del endpoint de revocación ni la prueba en Android.

Resultado confirmado por Pierre desde su PowerShell el 19-11-2026:
`00:03 +8: All tests passed!`. El tema de estas pruebas usa InkRipple para
evitar depender de shaders gráficos. El tema de la app conserva su apariencia.
La comprobación manual del cierre sin conexión se confirmó posteriormente,
como se detalla a continuación.

## Comprobación manual en el emulador Android

Después de ejecutar la app en el emulador con el destino HTTPS:

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
& "C:\dev\flutter\bin\flutter.bat" run -d emulator-5554 "--dart-define=API_BASE_URL=https://club-ayuwn.onrender.com"
```

Se genera una APK de distribución únicamente cuando Pierre lo solicite.

1. Iniciar sesión, cerrar sesión con conexión y comprobar el formulario vacío.
2. Volver a iniciar sesión, regresar al menú y desactivar la conexión del
   dispositivo. Pulsar «Cerrar sesión»: debe volver al formulario vacío y
   mostrar el aviso de confirmación pendiente cuando termine el intento.
3. Restaurar la conexión. No debe reaparecer el menú anterior al pulsar Atrás;
   un nuevo acceso debe requerir credenciales.

Resultado manual confirmado por Pierre el 19-11-2026, código `4c4dc17`:

- Con conexión, cerrar sesión vuelve al formulario con usuario y contraseña
  vacíos.
- En la prueba sin conexión, aparece el aviso de salida del dispositivo y
  confirmación del servidor no disponible.
- Al pulsar Atrás, Android cierra la app. Tras abrirla de nuevo, la sesión
  permanece cerrada y se requiere iniciar sesión.

Estas observaciones comprueban la salida visible del dispositivo. No demuestran
revocación del token en Django durante la pérdida de red ni una prueba de cierre
forzado del proceso Android.
