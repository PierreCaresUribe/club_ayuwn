# Datos ficticios de la demostración

Conjunto versionado `club-ayuwn-demo-v1`, definido en `demo_population.py`.
Son personas inventadas sin datos de contacto ni información médica o deportiva
añadida. Los nombres de grupo son administrativos, no categorías deportivas.

| Cuenta | Nombre ficticio | Rol |
|---|---|---|
| camila.solis | Camila Solís Leiva | Apoderada |
| valentina.munoz | Valentina Muñoz Araya | Apoderada |
| daniela.contreras | Daniela Contreras Soto | Apoderada |
| natalia.ferrada | Natalia Ferrada Rivas | Docente |
| fernanda.lagos | Fernanda Lagos Morales | Docente |

Las nueve alumnas son Emilia, Martina y Antonia Rojas Solís; Sofía, Isidora y
Florencia Pérez Muñoz; y Julieta, Amanda y Catalina Fuentes Contreras.
Cada familia tiene su apoderada principal. Solo se concede inicialmente la
facultad de consulta. Natalia tiene el Grupo Mañana (cinco alumnas) y Fernanda
el Grupo Tarde (cuatro). Los docentes solo consultan sus grupos y las apoderadas
solo las tres alumnas vinculadas a cada una.

No se crea otro administrador ni cuentas de alumnas. `admin_demo` es el actor
autorizado de las altas. Las cuentas ordinarias se registran pendientes, se
activan por el endpoint existente con contraseñas aleatorias independientes
y después pueden iniciar sesión por el flujo normal. Las contraseñas no se
incluyen en este documento, en Git ni en las bitácoras. La activación se hace
en nombre de personas ficticias exclusivamente para preparar la demostración;
las personas reales deben elegir su propia contraseña al activar su cuenta.

El operador utiliza HTTPS y autenticación JWT contra el servicio de demostración
confirmado. Nunca sigue redirecciones con credenciales ni imprime cuerpos de
error. Los códigos solo se utilizan en memoria y las credenciales de los perfiles
deben quedar en un almacén privado cifrado, fuera del repositorio. El archivo de
estado identifica este conjunto y conserva sus claves y referencias.

No se ejecuta al iniciar el servidor ni se añade un endpoint de carga masiva.
Un operador autorizado proporciona al módulo `DemoPopulation` una conexión
directa con el usuario SQL limitado, un cliente `DemoAPI`, el estado privado y
una función que lo persiste de forma segura. Antes debe verificar que la conexión
pertenece al proyecto de demostración y preparar un punto de recuperación.
Solo los dos grupos se dan de alta mediante SQL: todavía no existe una API de
alta de grupos. Cuentas, activaciones, fichas, tutelas y asignaciones pasan por
los endpoints actuales y conservan su auditoría y transacciones.

Las peticiones de registro tienen UUID deterministas para poder continuar una
carga interrumpida sin duplicar cuentas o alumnas. El operador se serializa con
un bloqueo de sesión de PostgreSQL. Se conservan los cambios posteriores de
nombres, contraseñas, grupos o revocaciones. Las coincidencias con usuarios
ajenos o la pérdida de credenciales de perfiles activos requieren revisión;
no provocan restablecimientos automáticos. No elimina ni reinicia datos.

Las fechas de los registros proceden de la API. El inicio de las asignaciones
se toma del reloj de PostgreSQL, no del celular. Una interrupción puede dejar
un subconjunto creado; cada ficha creada ya tiene su tutela en la misma
transacción. El mismo conjunto y su archivo privado permiten continuar.

`club/tests_demo_population.py` prueba altas por las vistas reales, autorización,
logout/revocación, reintentos, conservación de cambios y continuación tras un
fallo. Usa PostgreSQL temporal y el cliente de pruebas de DRF: no se confunde
con una comprobación de red/TLS. Esta última se realiza por separado contra
Render antes y después de la carga autorizada.
