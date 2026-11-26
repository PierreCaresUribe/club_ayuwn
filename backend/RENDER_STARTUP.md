# Build y arranque de Render

La preparación de la base se ejecuta durante el build, antes de que Render
espere la apertura del puerto del servicio web. Mantiene el bloqueo de despliegue,
la cuenta exclusiva de migraciones y la verificación del usuario operativo.

Build Command, desde la raíz del repositorio:

```sh
pip install -r backend/requirements-render.txt && python -B backend/manage.py collectstatic --noinput && python -u -B backend/start_render.py --prepare-only
```

Start Command:

```sh
python -u -B backend/start_render.py --serve-only
```

`--prepare-only` hace check, migrate, inicialización administrativa idempotente y
permisos. No inicia un servidor. Publica la fase en curso sin credenciales y usa
límites de espera de bloqueos, consultas y procesos. Un fallo detiene el build.

`--serve-only` comprueba permisos con el usuario operativo y ejecuta
`migrate --check --noinput --skip-checks`, que no aplica migraciones. Solo después
inicia Gunicorn en `0.0.0.0:$PORT`. El entorno de Gunicorn excluye la conexión del
propietario y la contraseña de inicialización. No se utiliza un puerto provisional
ni una respuesta de salud que oculte una preparación fallida.

El modo sin argumentos conserva el arranque combinado anterior por compatibilidad.
Los avisos HSTS de subdominios y preload son decisiones explícitas de esta
demostración; no impiden el arranque y no se cambian para silenciar los mensajes.

La migración 0027 ya se comprobó en la copia de Neon. Sus columnas nuevas tienen
valores compatibles con las inserciones del código anterior durante el despliegue.

Referencias: [Django en Render](https://render.com/docs/deploy-django) y
[puerto del servicio](https://render.com/docs/web-services#port-binding).
