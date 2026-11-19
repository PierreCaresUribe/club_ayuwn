# APK de demostración con el backend público

Backend confirmado: `https://club-ayuwn.onrender.com`.
La app usa esa dirección al compilar; las claves de Django, JWT y PostgreSQL
nunca deben introducirse en Flutter ni en `--dart-define`.

Desde PowerShell:

El modo de desarrollo usa Render por defecto. El parámetro explícito del comando
conserva visible el destino de la demostración. Para pruebas locales se puede
indicar `--dart-define=API_BASE_URL=http://10.0.2.2:8000` en debug; las versiones
de entrega siguen exigiendo un destino HTTPS explícito.

```powershell
cd "C:\Users\Pier\Desktop\tesis\club_ayuwn\mobile"
& "C:\dev\flutter\bin\flutter.bat" build apk --release --no-pub "--dart-define=API_BASE_URL=https://club-ayuwn.onrender.com"
```

La salida esperada tras una compilación correcta es
`build/app/outputs/flutter-apk/app-release.apk`. El comando genera una APK
universal para las arquitecturas Android habilitadas por Flutter. Confirmar
la salida, sus arquitecturas, firma, permiso de Internet y compatibilidad
antes de distribuir o instalar. No afirmar que ya existe por ejecutar solo
el compilador Dart.

El manifiesto principal incluye INTERNET y deshabilita tráfico sin cifrar.
La configuración debug mantiene la excepción local previa para `10.0.2.2`.
La versión de entrega también rechaza HTTP y una API ausente mediante Dart.

Para este PC de 8 GB, el heap de Gradle tiene un máximo de 1536 MiB y metaspace
de 512 MiB; se usa un worker, sin tareas paralelas y con Kotlin en el mismo
proceso. El consumo total también incluye otros procesos y memoria nativa.
Compilar con el emulador y Android Studio cerrados. No se modificó la
configuración global de Gradle ni se detuvieron servicios del PC.

La configuración de firma existente usa la clave debug del PC incluso para
el tipo release. Esta APK es una distribución de prueba del prototipo; la
firma y custodia de una entrega productiva requieren su propia preparación.
No guardar claves o contraseñas de firma en el repositorio.

Comprobaciones automatizadas realizadas: contrato de URI con el destino HTTPS
real y rechazo del destino HTTP en entrega; programa Dart completo compilado
en kernel AOT con `dart.vm.product=true` y el destino público. El build completo
Flutter/Gradle desde la terminal del agente sigue bloqueado por `CreateFile
failed 5` al ejecutar Git. El titular lo ejecutó después en su sesión normal y
generó una APK universal de 53.682.084 bytes, con SHA-256
`97bd338e46f5b28d10967fc3b17f0edfa1537552dbb36da0b9e3b9336e8c2881`.
Se revisaron firma, permiso INTERNET, HTTPS y alineación de páginas; el titular
confirmó instalación e inicio de sesión contra Render en el Android físico.
Los recorridos de datos y autorización en ese dispositivo siguen comprobándose
por incrementos. No equivale a una validación de todos los requisitos del MVP.
